
## mutiny settings

- target directory: `.`
- test command: `python3 -m pytest -q -x -p no:cacheprovider`
- only mutate: `slugify/*.py`

A test only counts as catching a bug when `python3 -m mutiny verify` says
`"proven": true` for it. Keep the `# mutiny-mutant:` header that `verify`
writes; the pipeline's `mutiny:reverify` job proves the file again from it.
