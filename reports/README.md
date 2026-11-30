# reports/: reports of the server tests

Double-click **ANTARES server test** on the desktop (`launchers/Server_test.sh`): it runs the test of the current
development step (`tools/server_test.sh`, read only), asks at the end what was seen and writes
`reports/<test>_<server>_<time>.txt`. Upload that file to GitHub (ANTARES-srv, folder `reports/`, "Add file >
Upload files") and tell Claude.

The `.txt` files are ignored by git on the servers, so a `git pull` that brings an uploaded report never stops.
