# shop: the demo target

A small pricing and refunds module of the kind a coding assistant writes in a
minute, with the tests it writes alongside: every test passes and every line is
covered. Mutiny is pointed at it in this project's pipeline to show what that
coverage is worth.

```bash
cd examples/shop
python3 -m pytest -q                                   # green
python3 -m mutiny . --test "python3 -m pytest -q -x" --no-docker
```
