"""Knowledge base member permissions."""
from alembic import op
import sqlalchemy as sa
revision = "20260908_0017"
down_revision = "20260907_0016"
branch_labels = None
depends_on = None
def upgrade():
    op.create_table("knowledge_grants",
        sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("member_id", sa.String(64), primary_key=True),
        sa.Column("access", sa.String(16), nullable=False))
def downgrade():
    op.drop_table("knowledge_grants")
