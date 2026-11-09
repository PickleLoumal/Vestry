# Python CloudKit trial

This is a backend-only connectivity trial, not enabled ledger synchronization.
It uses CloudKit Web Services and the current user's **private development**
database. No browser automation, Swift helper, signing or app build is needed.
The client is synchronous and sequential; it is not wired into FastAPI routes.

Set these in the local process environment (do not paste secrets into chat):

- `VESTRY_CLOUDKIT_CONTAINER`: an existing registered `iCloud.…` container.
- `VESTRY_CLOUDKIT_API_TOKEN`: that container's CloudKit Web Services API token.
- `VESTRY_CLOUDKIT_WEB_AUTH_TOKEN`: an authorized user's CloudKit web token.

An Apple developer membership, App Store Connect key or Developer ID certificate
does not replace these tokens. A CloudKit server-to-server key only accesses the
public database. Private access requires a user web token obtained through Apple's
authorization flow or a provisioned native client. This script consumes an
existing token; it does not implement that initial authorization flow.

```sh
source venv/bin/activate
python -m scripts.cloudkit_probe status
python -m scripts.cloudkit_probe roundtrip
```

`status` checks the current user. `roundtrip` also creates one UUID-named record
of type `VestryConnectivityProbe`, fetches and verifies its random payload, then
deletes it with its change tag. All requests go to `api.apple-cloudkit.com`.
The trial never opens the ledger and never uploads financial data.

Each request has a 30-second timeout. The client consumes rotated user tokens
in memory. It neither logs nor persists tokens; a later process may require a
fresh authorization token. Production integration will need per-user credential
storage and renewal. The CLI prints a record name before creating it. If creation
times out, the process is interrupted, or cleanup fails, that record may need
manual cleanup. The development schema type can remain even after deletion.

Exit codes: 0 = successful requested check; 1 = API/validation failure;
2 = missing configuration or invalid command. Passing mock tests does not prove
live CloudKit access, multi-device sync or offline conflict handling.

References:
- [Authentication](https://developer.apple.com/library/archive/documentation/DataManagement/Conceptual/CloudKitWebServicesReference/SettingUpWebServices.html)
- [Record modification](https://developer.apple.com/library/archive/documentation/DataManagement/Conceptual/CloudKitWebServicesReference/ModifyRecords.html)
- [Record lookup](https://developer.apple.com/library/archive/documentation/DataManagement/Conceptual/CloudKitWebServicesReference/LookupRecords.html)
