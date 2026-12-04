"""Makes every test use a separate database."""

import os

# Must come before any test imports the API, which loads backend/.env.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["TUTOGEN_DATABASE_URL"] = (
    "postgresql+psycopg://tutogen:tutogen@localhost:5432/tutogen_pytest_test"
)
