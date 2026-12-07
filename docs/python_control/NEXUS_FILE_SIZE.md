# Why the new NeXus files are much smaller than the old ones

Since 2026-12-01 the `.nxs` file of a scan is written by ANTARES Python Control itself (`acquisition/nexus_file.py`),
no longer by the SOLEIL recording chain (ScanServer -> TangoRecorder / RecordingManager) driven by COOX. The layout
is the same ANTARES (COOX) layout, so ARPES viewer opens both kinds of file the same way. The new files are much
smaller for the reasons below. **None of them throws away measured counts without the user asking for it.**

## 1. The cuts are compressed

Every analyser cut is stored in a chunked HDF5 dataset, one chunk per point, with gzip compression (level 4):
`data_12` (SPEM / Focus cube), `data_11` (Map/Cut), `Image32_1` (photon-energy scan), the EDCs. A detector image
has many channels with zero or few counts and compresses very well; gzip is lossless, so the numbers read back are
exactly the numbers measured. As far as we know the SOLEIL recorder wrote the cuts uncompressed; this is the point to
confirm on an old file (the script at the end prints the compression of every large dataset).

## 2. SPEM and Focus save 20 angle slices by default

A SPEM has thousands of points. The field **Slices saved in the file** (SPEM, Focus: default 20; Motor scan: default
All; All / 400 ... 10) sums the angle slices of each cut when the point is saved; the energy axis is kept whole and
the angle scale follows. For a 50 x 50 SPEM with 983 energy channels (int32):

| slices saved | cube before compression |
|---|---|
| 800 (whole detector) | 2500 x 800 x 983 x 4 B = 7.9 GB |
| 20 (default) | 2500 x 20 x 983 x 4 B = 0.20 GB |

In a SPEM the spatial image is what is wanted; the angle resolution of each point is rarely needed. Choose *All* when
it is (and the 2D size check, `max_2d_file_mb`, tells beforehand when a scan would be too large). The analyser
itself always measures on the whole detector; only what is saved changes.

## 3. Nothing is written twice

With the ScanServer every "sensor" was recorded at every point, also those that do not change. In COOX's Map
(read on scan.1 while COOX measured, 2026-11-12) the sensors were the image, the six scale numbers and the energy and
angle scales as full arrays (`mbs-parser/escale`, `xscale`: about 1800 numbers per point). The new file writes the scales once per entry for a SPEM, six numbers per point for a Map, and each axis as
`from / to / delta`.

## 4. Only what is useful about the beamline

The SOLEIL recorder added the beamline attributes of its own configuration. The new file writes, once at the start of each scan
step, every motor position, the photon energy, the sample temperature, the ring current and the polarisation (a few
dozen numbers: what ARPES viewer's experiment log reads), plus the point records (positions read back at every
point) as JSON.

## 5. Space is used only by points measured

A SPEM cube is created at its full size but HDF5 stores only the chunks written: a stopped scan does not occupy the
space of the points it never measured.

## Recording values at every point (new, card "Data format")

As the ScanServer did, any Tango attribute can now be read at **every point** (e.g. the sample temperature during a
long SPEM): Data acquisition -> **Data format** -> *At every point* -> Add -> Save. This costs 8 bytes per point and
attribute (3 attributes x 4000 points = 96 kB) and one Tango read per point (a few ms). Default: nothing at every
point, the list at the start as before.

## Check it on two files

```python
import h5py, sys

def show(path):
    with h5py.File(path, "r") as f:
        def visit(name, obj):
            if isinstance(obj, h5py.Dataset) and obj.size > 1000:
                print("%-50s %-22s %-8s %-6s %8.1f MB stored" % (name, obj.shape, obj.dtype, obj.compression,
                      obj.id.get_storage_size() / 1e6))
        f.visititems(visit)

for p in sys.argv[1:]:
    print("==", p); show(p)
```

`python show_nxs.py old_coox_file.nxs new_file.nxs` lists, for every large dataset, its shape (the number of angle
slices), its type, its compression and the space it really takes on disk.
