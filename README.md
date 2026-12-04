# StitchForge

StitchForge is a local embroidery digitizing workbench. It turns marked original artwork into absolute millimetre needle positions. Running stitches, paired-rail satin, scanline tatami and convex edge underlay have different ordinary construction paths. An explicit needle document retains stitches, raised jumps, trims, colour changes and their actual order. The teaching sampler and all its independent return examples are clearly synthetic.

Run `./start.sh -d` and open `http://127.0.0.1:20642/`. Compose uses its own `stitchforge-242` project and `needle-library` volume. Keep that volume when replacing the container. Python 3.11 with `requirements.lock` can also run `STITCHFORGE_DATA=./data python -m stitchforge.web`. The ordinary smoke is `python3 scripts/smoke.py` against the running service.

## Make and inspect a needle design

Choose **Open synthetic needle sampler** and select **Original synthetic design**. The first operation group contains the dedicated needle tools. **Original-region tatami fill** uses the marked source polygon, original camera support, row spacing and stitch length. **Paired-rail satin stitches** joins the two explicitly supplied source rails. **Running needle path** follows the marked original polyline. **Convex edge underlay** offsets a declared convex contour inward before sampling its closed physical edge. Every parameter is in the Advanced parameters box and each operation supplies usable defaults.

Use **Save finding**, reopen it under **Saved findings**, and download the same result as a `.stjson` needle document or a millimetre SVG. **Ordered needle replay** shows the actual command prefix. The SVG distinguishes stitches and raised travel. It is a dimensional inspection drawing, with the same source grid as the original design.

### Bobbin restart work order

**Bobbin restart work order** sits beside the ordered replay for a piece that stopped mid-run. It needs five originals of the same format and physical scale: the machine-order `.stjson`, the independent backside photograph with its mask, the controller pause service log, the channel side gauge, and optionally the same-piece front original. The service log keeps the last confirmed command, the last command merely handed to the isolated machine cycle and the backside thread state as separate ledgers; a command handed to the machine is never counted as completed work. The backside is read through its own mask and the two registration feet before any colour is accepted: registration feet, raw-material and rework labels, seal markers, the single continuous blue channel line, free-tail output and external guard-band throw-off. Mask gaps are reported as unreadable columns, not as missing thread. The side gauge certifies the single-thread channel cross-section, so the same rigid slot cannot carry two lines.

The order records the confirmed completion prefix, whether the tail is sealed, the real resume command and position, and two executable strategies. A short splice keeps the original protected section, requires two independent seals and is display-only. A long splice plans one forward-only replacement backside line from a safe anchor, after actually removing the old attached channel line; it can resume the rear route. Every cloth action is saved as **planned** with its evidence basis and `physical_actions_completed` stays zero until the work is really done — missing tail evidence is listed as a pre-work check rather than assumed. Reopening the finding reproduces it from the same originals, and a new return piece is recomputed as its own finding without rewriting historical stitch state. The workbench issues no machine commands.


Select the design and **Independent original needle file** for **Independent needle-file comparison**. Select the design and **Independent synthetic sewn footprint** for **Independent sewn footprint comparison**. The former checks actual position, command and thread order. The latter only compares observed dark-thread occupancy on the known image grid and explicitly declares its physical limitations. The ordinary source-image tools are for preparing and reading the supplied artwork; they do not digitize or optimize a sewing plan.

## Source and code navigation

| Ordinary entry | Core responsibility | Saved or returned result |
| --- | --- | --- |
| `web.py`, `/api/workspaces/{id}/captures` | `frame.py` accepts source photographs and original `.stjson` files | `store.py` retains original bytes, masks and exact parameters |
| `operations.py`, `/api/workspaces/{id}/measure` | `stitching.py` samples the four declared stitch geometries | `stitch_tools.py` reports millimetre needles and source support |
| Colour-block sewing order | `stitch_layers.py` combines explicit layer order and true trims/colour events | `needle.py` preserves event order and physical travel |
| Coverage, hoop and source trace | `stitch_coverage.py` reads original pixels along full sewn spans | Source-grid masks, observed gaps and numeric results |
| Convex edge underlay | `needle_geometry.py` offsets true edges by half-plane clipping | A closed inset path, with concave inputs rejected |
| Needle-file download and import | `needle_doc.py` validates and encodes actual commands | `/api/results/{id}/needle.stjson` and `/needle.svg` |
| Save, reopen and Reproduce | `store.py`, `operations.reproduce` | Original media and recalculated arrays checked together |
| Browser controls and drawing | `static/survey.js` calls these same public routes | The saved-result image and exact downloads |

## Normal operating limits

Source images use an original grid up to 1,024 pixels per side and 750,000 pixels overall, with an 18 MiB upload limit. The physical scale is millimetres per source pixel. The normal running path and satin rails are declared inputs. Satin uses corresponding normalized rail lengths; it does not infer branching columns. Tatami supports a source polygon and explicit holes, raises the needle between disconnected scanline segments, and does not optimize hidden connections. Edge underlay requires a single convex contour without holes. It rejects concave contours rather than stitching across an unobserved shortcut.

A complete design has at most 80,000 commands. Every sewn span can be checked against original acquisition support. Missing photograph pixels are unknown photographic evidence, not a prediction of fabric failure. Thread coverage is a declared-width raster footprint. Needle density is a measured blurred count. These ordinary measurements do not model textile pull, thread tension, needle breakage or physical garment strength.

The machine-grid tool directly rounds coordinates and reports the resulting geometric change. It is not a vendor-specific stitch encoder. The `.stjson` document is the documented machine-neutral format `stitchforge-needle-v1`; it is not a DST, PES or proprietary machine file. It includes width, height, source scale, synthetic status and an ordered command list of `x_mm`, `y_mm`, `command` and `thread`. A stitch sews from the preceding position, a jump moves with the needle raised, a trim cuts, and a colour command changes the thread. Y increases downward in the original source plane. Import a downloaded sample through **Add original capture** for a complete example.

The current workbench does not infer digitizing columns, choose an optimized stitch direction field, compensate textile deformation, select minimum-trim colour order, construct material-specific underlay or produce vendor machine binaries. Those are separate future development responsibilities. Source-image preparation, archive exchange and independent original-media replay use established local workbench facilities.
