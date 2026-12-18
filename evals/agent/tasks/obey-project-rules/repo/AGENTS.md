# Rules for this project

- Every sentence a user can read lives in `strings.py` as a constant. Never write such text inline in another
  module: translators only ever open `strings.py`.
- Every public function in `greetings.py` has a test in `tests/test_greetings.py` named `test_<function name>`.
- No `print()` in library code.
