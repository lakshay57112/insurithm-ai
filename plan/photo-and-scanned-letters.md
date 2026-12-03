# Plan: Read rejection letters from photos and scans
From [intent](../intent/photo-and-scanned-letters.md) and [spec](../spec/photo-and-scanned-letters.md), both accepted 30 Nov 2026 (spec changed the same day: HEIC added).
Author: Lakshay. Status: accepted.

## Files that change

New:
- `src/insurithm/image_text.py`. Child-process OCR for one image. Bytes in on stdin, JSON out (`text`, `confidence`, or an error code and message). Checks the format from the first bytes (JPEG, PNG, or HEIC/HEIF through `pillow_heif.register_heif_opener()`). Checks the pixel count from the header before decoding fully: JPEG up to 50 MP (over 24 MP it's decoded at a reduced size with `Image.draft`), PNG and HEIC up to 25 MP (spec N3, changed 30 Nov), and a HEIC over that gets the "too large, use the normal camera setting" message. Fixes rotation with `ImageOps.exif_transpose`, converts to greyscale and runs `tesseract - - --psm 4 -l eng tsv`. The text comes from the TSV words in reading order. Confidence is the mean of the word confidences.
- `tests/images.py`. Test helper that renders letter text to a "scan" or a "photo" (blur, tilt, low contrast) with Pillow, like `tests/pdfs.py` does for PDFs. It can also save an image-only PDF and a HEIC file (the `pillow-heif` wheels include an encoder), so no binary test files are committed.
- `tests/test_image_text.py`.
- `src/insurithm/evals/ocr_eval.py`. Facts-match report on the gold letters rendered as scans and photos, plus `data/gold/photos/` when that folder exists.
- `tests/test_ocr_eval.py`. Floor on the facts-match rate.
- `Dockerfile`. `python:3.13-slim` plus `tesseract-ocr` and `tesseract-ocr-eng` from apt, `pip install .`, the same start command as now.

Changed:
- `src/insurithm/pdf_text.py`. Return characters per page as well as the text. A new child entry renders one page with pypdfium2 at 300 dpi and runs the same OCR code as `image_text.py`.
- `src/insurithm/api.py`. `/extract-letter` routes JPEG and PNG to `image_text`. For a PDF, every page with fewer than 30 characters is OCR'd in its own child (30 s limit each, at most 10 such pages). The response adds `source`, `confidence` and `pages_read_by_ocr`, and `kind` stays as it is. If `tesseract` isn't installed, it answers 503 "Reading photos isn't set up on this server." `NewCase` gets `letter_from_ocr: bool = False`, and when it's true the intake adds the case note "Letter text was read from a photo or scan and checked by the person."
- `src/insurithm/web/assets/app.js`. The letter input accepts `image/jpeg,image/png,image/heic,image/heif,.heic,.heif`. "Add another page" lets people add up to 10 photos in order, and the texts are joined with a blank line. It shows the R4 notice and the "I've checked the text" tick box, and Review stays off until it's ticked. Sends `letter_from_ocr`.
- `pyproject.toml`. Add `Pillow`, `pillow-heif` and `pypdfium2`.
- `render.yaml`. `runtime: docker`.
- `.github/workflows/tests.yml`. `sudo apt-get install -y tesseract-ocr` on the Ubuntu jobs. Windows stays as it is, and OCR tests skip when `tesseract` isn't found.
- `tests/test_uploads.py`. Two assertions describe the old behaviour on purpose and must change. A PNG is no longer refused with 415. A blank PDF now gets the "couldn't read clearly" message instead of "paste the text".
- `README.md` and `docs/architecture.md`. Limitations, threat notes, Windows setup (install Tesseract), the OCR eval numbers, and a note that `pillow-heif` bundles LGPL and GPL libraries (spec N6).

## Order of work
Each step ends with `pytest` green before the next one starts.

1. **Image OCR on its own.** Write `tests/images.py` and `tests/test_image_text.py` first, then `image_text.py`. Nothing user-facing changes yet.
2. **Scanned PDFs.** Characters per page and the per-page OCR child in `pdf_text.py`, with tests for an image-only PDF and a mixed text-and-scan PDF.
3. **API.** Wire `/extract-letter`, the new fields, the 503 and the new messages. Update the two old assertions in `test_uploads.py`. Add `letter_from_ocr` and the case note.
4. **Web page.** Photos, "Add another page", the notice and the tick box. Check by hand with `python examples/demo_server.py`.
5. **Eval.** `ocr_eval.py` and its floor test, set just under the measured numbers.
6. **Deploy.** Before writing the Dockerfile, check in the Render dashboard that a free instance can run a Docker service (spec C1). Then write the Dockerfile, run the resource check with `docker run --memory=512m --cpus=0.1`, update `render.yaml` and the CI.
7. **Docs.** README and architecture notes.

## Risks
- **Text PDFs break (R6).** Riskiest step: 3. Every existing test must pass unchanged, apart from the two assertions named above. Any other change to an old test means stop and look.
- **Render free plan won't run Docker (C1).** Checked at the start of step 6. If it won't, stop and go back to the spec. Don't swap in RapidOCR, which needs about 500 MB per page.
- **Memory or speed on 0.1 CPU (C2).** The 59 MB and 0.3 to 0.55 s numbers come from a 2-CPU machine. Step 6 measures the real thing. If a page takes more than 30 s, lower the render resolution to 200 dpi before anything else.
- **Tesseract missing locally or in the Windows CI job.** The API answers 503 with a plain message, and OCR tests skip with a reason. They never fail silently or pass by accident.
- **Big HEIC photos use too much memory.** A 48 MP HEIC took about 430 MB to decode in testing. The 25 MP cap stops that, and step 6 measures a 24 MP HEIC inside the 512 MB container. If it doesn't fit, lower the HEIC cap to 16 MP. A 12 MP photo (the usual iPhone size) used about 135 MB.
- **iPhone Safari changes the file.** Safari often turns a HEIC photo into a JPEG while uploading it, so a test with HEIC files alone could miss what real iPhone users send. Step 4 includes uploading from a real iPhone in Safari.
- **Hostile images.** Size limit, pixel limit before full decode, child process with time and memory limits, and no secrets in the child's environment. Same rules as `pdf_text.py`.
- **OCR misreads a number (C4).** Not fixable in code. That's why the tick box is required and the eval reports facts-match.
- **Location data in test photos.** Strip EXIF from `data/gold/photos/` before committing them.

Rejected alternatives: `pytesseract`, because calling the CLI directly avoids a dependency and fits the child-process pattern. OCR'ing a whole PDF in one child, because the time limit can't be known in advance. A multi-file endpoint, because spec R3 keeps one file per call.

## Proof
- `pytest` passes on Python 3.11, 3.12 and 3.13 on Ubuntu with Tesseract, and on Windows with OCR tests skipped.
- New tests cover: JPEG, PNG and HEIC read; a non-image refused; pixel limits (JPEG over 50 MP, PNG or HEIC over 25 MP) refused with the right message; a large JPEG decoded at a reduced size; EXIF rotation fixed; low confidence refused; an image-only PDF and a mixed PDF read; the response fields; the 503 without Tesseract; Review disabled until the tick box is ticked; the case note written when `letter_from_ocr` is true.
- `python -m insurithm.evals.ocr_eval` gives at least 14/15 on scans and 12/15 on photos, against the spike's 15/15 and 13/15.
- Resource check in Docker with `--memory=512m --cpus=0.1`: the service stays under 300 MB during OCR of a 12 MP JPEG or HEIC, a 24 MP HEIC still fits in 512 MB, and a page takes 10 s or less after warm-up.
- By hand on the demo server: upload a photo, including one from an iPhone in Safari, see the notice, Review stays off until the tick box is ticked, and the review then runs as usual.
- The facts-match on real phone photos (`data/gold/photos/`) is reported in the README (spec C4).

## Build notes (30 Nov 2026)
Where the build differed from this plan, and why:
- **A third old assertion changed.** `test_a_text_letter_is_read` compares the whole response, so it now lists the three new fields (spec R7). Nothing else in the old tests changed.
- **`pdf_text.py` is unchanged.** Its page texts already give the characters per page. Rendering a scanned page and reading it live in `image_text.py` (the `pdfpage` mode), so there is one OCR path.
- **The image helper lives in `src/insurithm/evals/letter_images.py`**, not `tests/images.py`, because the OCR eval uses it too.
- **The font matters.** With Pillow's built-in font, only 6 of 15 computer-made photos read back correctly, against 12 of 15 with DejaVu Sans. The renders use DejaVu Sans (Linux) or Arial (Windows), and CI installs `fonts-dejavu-core`.
- **The OCR image is capped at 2500 px, not 3500.** That's about 300 dpi for a full-frame A4 photo. It cut the time per page by about 2 seconds on 0.1 CPU, with no loss on the eval.
- **The photo floor is 11/15.** The real code path measured 12/15. The spike's 13/15 used different photos.
- **`TESSERACT_CMD`** can point to tesseract.exe on Windows, and the default install folder is found on its own.
- **The resource check ran in a cgroup**, with the same 512 MB and 0.1 CPU limits as `docker run --memory=512m --cpus=0.1`, because Docker Hub couldn't be reached from the build machine. Render's own page says free web services can run Docker (spec C1).

## Proof results (30 Nov 2026)
- `pytest`: 204 passed (Linux, Python 3.13, Tesseract 5.3.4). With Tesseract missing, the OCR tests skip with a reason and none fail. The CI matrix runs on the first push.
- OCR eval: scans 15/15 (floor 14), photos 12/15 (floor 11).
- Resource check, whole service at 512 MB and 0.1 CPU:

  | Upload | Seconds | Peak memory |
  | --- | --- | --- |
  | 12 MP JPEG photo | 9.2 | 302 MB |
  | 12 MP HEIC photo | 11.4 | 321 MB |
  | 24 MP HEIC photo (with the cap raised to 25 MP for the test) | 12.9 | 371 MB |
  | Scanned PDF, 1 page | 10.9 | 263 MB |
  | Idle | | 182 MB |

  **Missed targets:** the service peaked above 300 MB for 12 MP photos (302 and 321 MB), and HEIC and scanned pages took 11 to 13 s instead of 10 or less. Nothing came near 512 MB, and nothing was killed.
- **Decided:** the iPhone's "24 MP" photo is 5712 × 4284 = 24.47 million pixels, just over the old 24 MP cap. It fits in memory (371 MB), so Lakshay raised the cap to 25 MP (spec N3). `test_a_normal_24_mp_iphone_photo_is_within_the_pixel_limit` failed on the old limit and passes now.
- By hand: the real page in headless Chrome passed 8 of 8 checks (photo read, Review off until ticked, a HEIC second page added in order, a new page clears the tick, the case note written, and a sample letter needs no tick). **Still to do:** an upload from a real iPhone in Safari.
- Real phone photos (`data/gold/photos/`): not measured yet.

## Changes after review (3 Dec 2026)
- **One read at a time.** The resource check measured one upload at a time, and a 24 MP photo already peaks at 371 MB of 512. Nothing stopped two from running at once, which could get the service killed. Reads now take a server-wide lock in `image_text._run_child`. A read that waits more than 90 seconds gets a 503: "The server is reading another photo right now. Try again in a minute." `test_photos_are_read_one_at_a_time` failed on the old code and passes now.
- **No Tesseract left running after a timeout.** On timeout only the Python child was killed, so its Tesseract kept running on the free plan's tenth of a CPU. The child now leads its own process group, and a timeout kills the whole group (`taskkill /T` on Windows). `test_a_read_that_times_out_leaves_no_tesseract_running` failed on the old code and passes now. Both new tests use a stand-in Tesseract script, so they skip on Windows.
- **The Docker image couldn't write its data folder.** The first real deploy (3 Dec) failed with `PermissionError: [Errno 13] Permission denied: 'insurithm_data'`: the app runs as the `app` user, but `WORKDIR` leaves `/app` owned by root. The Dockerfile now creates `insurithm_data` and gives it and `/app` to `app`. `tests/test_dockerfile.py` failed on the old Dockerfile and passes now. The image isn't built in CI, which is why this was missed.
- **Render region.** With the image fixed, the service in Singapore started but every Gemini call failed with "User location is not supported for the API use". The old Python service, also in Singapore, failed the same way, so it wasn't this change. A Render service can't change region, so a new Docker service, `insurithm-app`, runs in Oregon, where a real review completed. `render.yaml` now says `oregon` and `insurithm-app`.
