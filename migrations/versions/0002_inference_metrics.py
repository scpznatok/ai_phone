from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE jobs ADD COLUMN inference_seconds REAL")
    op.execute("CREATE INDEX jobs_model_created ON jobs (model, created DESC)")


def downgrade():
    op.execute("DROP INDEX jobs_model_created")
    op.execute("ALTER TABLE jobs DROP COLUMN inference_seconds")
