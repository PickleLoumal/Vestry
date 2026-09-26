# Card artwork

Source: [Cardentify](https://cards.no2.ac/), public catalogue snapshot imported
2026-09-25 after the Vestry owner confirmed authorization in the implementation task.
That confirmation is the basis for this import; this directory does not grant
an additional public license. Card artwork, logos and trademarks remain the
property of their respective rights holders. Cardentify owns its catalogue and
curation. Its publicly accessible website is not an open redistribution license.

The snapshot contains 557 card records, 594 image associations and 573 unique
artwork files. All wallet-source variants and discontinued designs are retained.
`provenance.json` preserves the source records, image URLs, source-file SHA-256
digests and import timestamp. The UI catalogue is
`frontend/src/components/accounts/card-art/catalogue.json`.

Raster images are packaged as WebP at quality 92, within 1200 × 1200 pixels,
without cropping or stretching. Vector images are preserved as supplied. The
app reads local packaged images; it does not contact Cardentify while browsing
or selecting artwork. Card selection is a device-local preference keyed by the
globally unique account ID, consistent with the existing card colors.

To refresh an authorized snapshot, from the repository root:

```sh
source venv/bin/activate
python scripts/sync_cardentify.py --authorized
```

The importer prepares all artwork before publishing the catalogue. Its explicit
authorization flag records operator intent; it does not itself confer rights.
