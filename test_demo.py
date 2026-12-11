import os
import unittest
from unittest import mock

from app import create_app
from database import db
from demo_data import generate_demo_password, seed_demo
from models import Izin, Kullanici, Personel
from utils import validate_password


class DemoSeedTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.messages = []

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_generated_password_meets_policy(self):
        for _ in range(50):
            self.assertTrue(validate_password(generate_demo_password())[0])

    def test_seeds_empty_sqlite_database_once(self):
        with mock.patch.dict(os.environ, {'DEMO_SEED': '', 'DEMO_ADMIN_PASSWORD': ''}):
            self.assertTrue(seed_demo(self.app, echo=self.messages.append))
            self.assertFalse(seed_demo(self.app, echo=self.messages.append))
        admin = Kullanici.query.one()
        self.assertEqual(admin.rol, 'Admin')
        self.assertEqual(Personel.query.count(), 300)
        self.assertGreater(Izin.query.count(), 0)
        self.assertTrue(all(i.bitis >= i.baslangic for i in Izin.query.all()))
        self.assertTrue(any('parola:' in m for m in self.messages))

    def test_uses_configured_password_without_logging_it(self):
        password = 'Demo-Parola-2026!'
        with mock.patch.dict(os.environ, {'DEMO_ADMIN_USERNAME': 'sunum', 'DEMO_ADMIN_PASSWORD': password}):
            seed_demo(self.app, echo=self.messages.append)
        self.assertEqual(Kullanici.query.one().kullanici_adi, 'sunum')
        self.assertFalse(any(password in m for m in self.messages))

    def test_disabled_by_flag(self):
        with mock.patch.dict(os.environ, {'DEMO_SEED': '0'}):
            self.assertFalse(seed_demo(self.app, echo=self.messages.append))
        self.assertEqual(Kullanici.query.count(), 0)


if __name__ == '__main__':
    unittest.main()
