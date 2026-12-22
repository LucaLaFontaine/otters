### 0.1.1-Beta

- Pretty much the first distributable release. 
- CHange the colorway and some other stuff that isn't memorable
- Built on the reorg branch. It's stable, should migrate it to main. WOuld have to make sure ExPS still works

### 0.1.4

- Really a lot has changed until now tbh
- Started actually doing versioning

### 0.2.0

- `update_equipment_data` upserts against jool_v2's partial unique index (`ON CONFLICT (data_stream, "timestamp") WHERE superseded_at IS NULL`): current values are refreshed in place, superseded history is left alone, and unknown references are rejected before the JOOL API is called
- Tests exercise a jool_v2-shaped schema (`superseded_at` column plus the partial unique index)
- First release carrying the previously unreleased main batch: file-loader init pruning, Sphinx docs consolidation + Pages deployment, JOOL connector OIDC (Keycloak) rewrite with UTC timestamp parsing, atomic meter imports, billing and regression fixes, and the new test suite
