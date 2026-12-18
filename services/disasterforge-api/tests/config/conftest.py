# Configuration tests are explicitly marked ``hermetic`` in their modules.
# Do not define a ``clean_db_fixture`` override here: the root conftest owns
# database safety and cleanup so nested conftests cannot bypass the guard.
