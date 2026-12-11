"""public holidays for working-day leave calculation

Revision ID: c7d2e9f4a1b6
Revises: b5e8f1a2c3d4
Create Date: 2026-12-11 18:00:00.000000

"""
from datetime import date

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c7d2e9f4a1b6'
down_revision = 'b5e8f1a2c3d4'
branch_labels = None
depends_on = None


# Türkiye public holidays (Law No. 2429). Eves are half days from 13:00.
HOLIDAYS = [
    (date(2026, 1, 1), 'Yılbaşı', False),
    (date(2026, 3, 19), 'Ramazan Bayramı Arifesi', True),
    (date(2026, 3, 20), 'Ramazan Bayramı 1. Gün', False),
    (date(2026, 3, 21), 'Ramazan Bayramı 2. Gün', False),
    (date(2026, 3, 22), 'Ramazan Bayramı 3. Gün', False),
    (date(2026, 4, 23), 'Ulusal Egemenlik ve Çocuk Bayramı', False),
    (date(2026, 5, 1), 'Emek ve Dayanışma Günü', False),
    (date(2026, 5, 19), "Atatürk'ü Anma, Gençlik ve Spor Bayramı", False),
    (date(2026, 5, 26), 'Kurban Bayramı Arifesi', True),
    (date(2026, 5, 27), 'Kurban Bayramı 1. Gün', False),
    (date(2026, 5, 28), 'Kurban Bayramı 2. Gün', False),
    (date(2026, 5, 29), 'Kurban Bayramı 3. Gün', False),
    (date(2026, 5, 30), 'Kurban Bayramı 4. Gün', False),
    (date(2026, 7, 15), 'Demokrasi ve Millî Birlik Günü', False),
    (date(2026, 8, 30), 'Zafer Bayramı', False),
    (date(2026, 10, 28), 'Cumhuriyet Bayramı Arifesi', True),
    (date(2026, 10, 29), 'Cumhuriyet Bayramı', False),
    (date(2027, 1, 1), 'Yılbaşı', False),
    (date(2027, 3, 8), 'Ramazan Bayramı Arifesi', True),
    (date(2027, 3, 9), 'Ramazan Bayramı 1. Gün', False),
    (date(2027, 3, 10), 'Ramazan Bayramı 2. Gün', False),
    (date(2027, 3, 11), 'Ramazan Bayramı 3. Gün', False),
    (date(2027, 4, 23), 'Ulusal Egemenlik ve Çocuk Bayramı', False),
    (date(2027, 5, 1), 'Emek ve Dayanışma Günü', False),
    (date(2027, 5, 15), 'Kurban Bayramı Arifesi', True),
    (date(2027, 5, 16), 'Kurban Bayramı 1. Gün', False),
    (date(2027, 5, 17), 'Kurban Bayramı 2. Gün', False),
    (date(2027, 5, 18), 'Kurban Bayramı 3. Gün', False),
    (date(2027, 5, 19), "Kurban Bayramı 4. Gün; Atatürk'ü Anma, Gençlik ve Spor Bayramı", False),
    (date(2027, 7, 15), 'Demokrasi ve Millî Birlik Günü', False),
    (date(2027, 8, 30), 'Zafer Bayramı', False),
    (date(2027, 10, 28), 'Cumhuriyet Bayramı Arifesi', True),
    (date(2027, 10, 29), 'Cumhuriyet Bayramı', False),
]


def upgrade():
    table = op.create_table(
        'resmi_tatiller',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tarih', sa.Date(), nullable=False),
        sa.Column('ad', sa.String(length=100), nullable=False),
        sa.Column('yarim_gun', sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('resmi_tatiller', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_resmi_tatiller_tarih'), ['tarih'], unique=True)

    op.bulk_insert(table, [
        {'tarih': tarih, 'ad': ad, 'yarim_gun': yarim} for tarih, ad, yarim in HOLIDAYS
    ])


def downgrade():
    with op.batch_alter_table('resmi_tatiller', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_resmi_tatiller_tarih'))
    op.drop_table('resmi_tatiller')
