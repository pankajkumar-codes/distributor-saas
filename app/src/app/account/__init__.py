"""Account-level actions that span every module: download all your data, and later closing the account
(issue #699, docs/ACCOUNT_CLOSURE.md). Like app.home and app.workspace, it reaches modules only through their
interface packages, and no module imports it."""
