"""allow DEAD status in ck_job_status

Revision ID: a294d7ad8977
Revises: d9ba94bfbaa5
Create Date: 2026-12-27 21:31:12.402083

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a294d7ad8977'
down_revision: Union[str, Sequence[str], None] = 'd9ba94bfbaa5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_jobs_status", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_status",
        "jobs",
        "status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'FAILED', 'DEAD')",
    )
    


def downgrade() -> None:
    op.drop_constraint("ck_jobs_status", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_status",
        "jobs",
        "status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'FAILED')",
    )
