### How to generate docs:

1. `pip install -r docs/requirements.txt`
2. From the `docs/` folder: `make html` (Windows: `make.bat html`)

The site is generated at `docs/_build/html/index.html` — full instructions and troubleshooting are in the docs themselves (*Generating the Docs*)

The docs are also published automatically at https://lucaclafontaine.github.io/otters/ on every push to `main`

### How to update the package:

**Releasing a new version**

1. Make your changes, commit them, and merge to `main`
2. Bump the `version` in `pyproject.toml` (e.g. `0.1.4`)
3. Add a `## 0.1.4` entry to `changelog.md` describing what changed
4. Commit, then tag the release and push:

   ```
   git tag v0.1.4
   git push origin main --tags
   ```

5. The release workflow runs the tests, builds the wheel + sdist, verifies the tag matches the version, and publishes a GitHub Release with the artifacts attached (release notes are generated automatically)

**Installing**

- Latest `main`: `pip install git+https://github.com/LucaLaFontaine/otters.git`
- Pinned release: `pip install "otters @ git+https://github.com/LucaLaFontaine/otters.git@v0.1.4"`
- Or download the wheel from the [releases page](https://github.com/LucaLaFontaine/otters/releases) and `pip install <wheel-file>`
- Locally from a clone: `pip install -e .`

Version tags follow `vMAJOR.MINOR.PATCH` (PEP 440); for pre-releases use e.g. `0.2.0b0` (the old `-Beta` suffixes were being silently normalized to `b0` anyway)

### Reading PDFs
If you use any of the functions that read PDFs you will need tabula (the package downloads itself), which runs on java. This means you also need [java](https://www.java.com/en/download/manual.jsp) on your computer which we cannot download for you easily.  

Barring that you can follow the official instructions [here](https://tabula-py.readthedocs.io/en/latest/getting_started.html) to get tabula working.