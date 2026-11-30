# Spec: Read rejection letters from photos and scans
Intent: [intent/photo-and-scanned-letters.md](../intent/photo-and-scanned-letters.md) (accepted 30 Nov 2026)
Author: Lakshay. Status: accepted.

Rules this spec was checked against: the threat notes and upload rules in `docs/architecture.md` and the limits in `README.md`. The repo has no `SKILL.md` files yet, so those two documents are the policy for now.

## 1. Summary
Let people upload a phone photo (JPG, PNG or HEIC) or a scanned PDF of their rejection letter. The server reads the text with Tesseract OCR in a separate process, shows it in the letter box, and the person checks and confirms it before the review runs. Nothing about the photo leaves our server or gets stored. Text PDFs work exactly as before.

## 2. Requirements

### What it must do
- **R1. Photos.** Accept JPG, PNG and HEIC/HEIF (the iPhone camera format) on the web page and on `POST /extract-letter`. Detect the type from the file's first bytes, not its name.
- **R2. Scanned PDFs.** If a PDF page has almost no text layer, read that page as an image. A PDF can mix text pages and scanned pages.
- **R3. Several photos for one letter.** The page lets the person add photos one by one, in order (page 1, page 2, ...). Each photo is one call to `/extract-letter`, and the page joins the texts in order. The API stays one file per call.
- **R4. Check before use.** Text that came from a photo or scan shows a notice: "Read from a photo. Check every date, amount and clause number against your letter." The Run button stays off until the person ticks "I've checked the text." The case notes record that the letter text was read from a photo and confirmed.
- **R5. Don't guess.** If the image is too blurry, dark or cut off (low OCR confidence, or almost no text found), answer 422 with a plain message: "We couldn't read this photo clearly. Take it again in good light, flat, with the whole page in the frame." Never return half-read text without saying so.
- **R6. Text PDFs unchanged.** Same code path, same output, and the existing tests stay green.
- **R7. Say where the text came from.** The response adds `source` (`text`, `pdf`, `scanned_pdf`, `photo`) and, for OCR, `confidence` (0 to 100) and `pages_read_by_ocr`.

### Limits it must respect
- **N1. Privacy.** The photo or scan never leaves our server, is never sent to Gemini or any other service, and is never stored. Image bytes and OCR text are never written to logs.
- **N2. Free plan.** Runs on the Render free plan (512 MB RAM, 0.1 CPU) together with the API.
- **N3. Untrusted files.** OCR runs in a child process with a time limit and a memory limit, like `pdf_text.py` does now. Keep the 5 MB and 30-page letter limits. Check the pixel count before decoding fully (decompression bombs). JPEG up to 50 megapixels, decoded at a reduced size when it's over 24. PNG and HEIC up to 25 megapixels, so an iPhone's normal "24 MP" photo (4284 x 5712, 24.47 million pixels) fits. HEIC can't be decoded at a reduced size, and a 48-megapixel HEIC used about 430 MB to decode in testing, which the free plan can't spare.
- **N4. Speed.** About 10 seconds or less per page on the free plan once the service is awake.
- **N5. English only.** Only the `eng` language data is installed.
- **N6. Licences.** Every new dependency has a licence that is fine for an MIT project. `pillow-heif` is BSD-3, but its wheels bundle libheif and libde265 (LGPL-3.0) and x265 (GPL-2.0). That's fine for running a web service, because we don't distribute those binaries. The README says which libraries are bundled.

## 3. Design

### What I compared
I ran a quick test on 30 images: all 15 sample letters from `data/gold/gold_cases.json`, each rendered once as a clean scan and once as a blurred, tilted, low-contrast "phone photo". "Facts match" means every date, amount, clause number, appeal window, claim number and policy number that `insurithm.facts` finds in the OCR text is the same as what it finds in the original text.

| Option | Facts match, scans | Facts match, photos | Peak memory per page | CPU time per page | Runs on Render's Python runtime? |
| --- | --- | --- | --- | --- | --- |
| **Tesseract 5** (CLI in a child process) | 15/15 | 13/15 | 59 MB | 0.3 to 0.55 s | No, needs Docker (no apt-get) |
| **RapidOCR** (pip, ONNX models) | 9/15 | 11/15 | 480 to 530 MB | 3 to 4.7 s | Yes, pip only |
| **Tesseract.js in the browser** | not tested | not tested | none on the server | runs on the person's phone | Yes, static files |

Notes: 5 of RapidOCR's scan misses had one cause (the claim number and policy number on the same line were glued together), which could be fixed. Its memory alone rules it out on a 512 MB plan. All the test images were made by a computer, so real phone photos will do worse than this. See concern C4.

### Recommendation
Tesseract 5, called as a command-line program from a child process, deployed with Docker on Render.

### How it fits together
```
upload -> /extract-letter -> first bytes?
   %PDF-        -> pdf_text child: text per page; pages with < 30 characters
                   are rendered to images (pypdfium2, 300 dpi) and OCR'd
   JPEG / PNG   -> image_text child: check size and pixels, fix rotation from EXIF,
                   greyscale, run tesseract (TSV output for confidence)
   anything else-> existing text path
-> text + source + confidence -> letter box -> person checks and ticks -> Run
```

### Files to add or change
- `src/insurithm/image_text.py` (new). Child-process OCR, built the same way as `pdf_text.py`: bytes in on stdin, JSON out, minimal environment with no secrets, time and memory limits. Uses Pillow to decode, `ImageOps.exif_transpose` to fix rotation, and the `tesseract` program with `--psm 4 -l eng` and TSV output.
- `src/insurithm/pdf_text.py`. Report characters per page. For near-empty pages, render with pypdfium2 and pass them to the OCR code.
- `src/insurithm/api.py`. Route JPEG and PNG by magic bytes, add `source`, `confidence` and `pages_read_by_ocr` to the response, and use the new error messages.
- `src/insurithm/web/index.html` and `assets/app.js`. Accept `image/jpeg,image/png`, add photos one at a time in order, show the notice and the "I've checked" tick box, and keep Run off until it's ticked.
- `Dockerfile` (new) and `render.yaml` (switch to `runtime: docker`). A Python 3.13 slim image with `tesseract-ocr` and `tesseract-ocr-eng` from apt.
- `pyproject.toml`. Add `Pillow` (MIT-CMU), `pillow-heif` (BSD-3, see N6) and `pypdfium2` (Apache-2.0 / BSD-3). Tesseract itself is Apache-2.0. No PyMuPDF, because it is AGPL.
- `.github/workflows/tests.yml`. Install `tesseract-ocr` on the Ubuntu jobs. On the Windows job, skip OCR tests if `tesseract` isn't found.
- `docs/architecture.md` and `README.md`. Update the threat notes, the limitations and the Windows setup (install Tesseract).

## 4. Flagged concerns
Resolved 30 Nov 2026: every proposal below was agreed as written.

- **C1. Deployment changes to Docker.** Render's native Python runtime can't install Tesseract. Render's free-tier page doesn't say whether free instances run Docker services, so this needs checking in the dashboard.
  *Proposal:* switch to Docker on the free plan. If free Docker isn't allowed, stop and come back to this spec rather than switching to RapidOCR.
- **C2. Memory and speed are estimates.** The numbers above come from a 2-CPU machine. On 0.1 CPU, Tesseract's 0.3 to 0.55 CPU seconds per page should be roughly 3 to 6 seconds, plus about a minute of start-up after 15 minutes idle.
  *Proposal:* measure in Docker with `--memory=512m --cpus=0.1` during Build, and set the OCR time limit to 30 seconds per page.
- **C3. Several photos: how many?** The intent says the number of pages isn't fixed.
  *Proposal:* up to 10 photos per letter, 5 MB each.
- **C4. Accuracy on real photos is unknown.** Even on computer-made photos, Tesseract missed an appeal window once and a clause number once. Either mistake changes a deadline or weakens an appeal.
  *Proposal:* keep the mandatory check (R4). Build a small real-photo test set: print the 15 sample letters, take phone photos in normal light, strip the EXIF location data, and commit them under `data/gold/photos/`. The change isn't done until the facts-match rate on those photos is reported in the README.
- **C5. The check is enforced on the web page only.** API clients send plain text to `/cases`, so the API can't tell whether it came from a photo.
  *Proposal:* web page only for now, plus the case note from R4. The API docs say OCR text must be checked by a person.
- **C6. iPhone photos.** iPhones save HEIC by default. WhatsApp sends JPEG.
  *Decision (changed 30 Nov 2026, after this spec was accepted):* support HEIC, within the limits in N3. HEIC check: 5 sample letters saved as 12 MP HEIC were all read with every fact correct. Decoding a 12 MP HEIC used about 135 MB, and the OCR after it about 50 to 65 MB. A HEIC over 25 MP (the iPhone "HEIF Max" setting) gets a clear message: "This photo is too large. Take it with the normal camera setting, or send it through WhatsApp." iPhone Safari often converts photos to JPEG when it uploads them, so test on a real iPhone as well as with HEIC files sent from a computer or an Android phone.
- **C7. On-device reading is another valid option.** Tesseract.js in the browser would keep the photo on the person's phone, which is even better for privacy, and would use no server memory. The costs: more JavaScript and WebAssembly, Content-Security-Policy changes, slow on cheap phones, and API clients can't use it.
  *Proposal:* not now. Server-side Tesseract matches the intent ("reading happens on our own server"). Revisit if the server can't keep up.

## 5. How it will be tested (for Stage 4)
- Unit tests: a non-image body, an image that is too large or has too many pixels, a HEIC read correctly (test files are made at test time, since the `pillow-heif` wheels include an encoder), a HEIC over 25 MP refused, an iPhone 24 MP photo allowed, EXIF rotation, a scanned PDF detected and read, a mixed text-and-scan PDF, a low-confidence refusal, the response fields, and the text-PDF path unchanged.
- OCR eval (`python -m insurithm.evals.ocr_eval`): the sample letters rendered as scans and photos, reporting the facts-match rate. A test holds a floor just under the measured numbers, like the retrieval test does now.
- Real-photo eval: the same report on `data/gold/photos/` (see C4).
- Resource check: peak memory and seconds per page inside the Docker image with the free plan's limits.

## 6. Out of scope
Same as the intent: scanned policy documents, handwriting, other languages and translation. Also in-browser OCR (C7).

## 7. Open questions carried forward
None. The intent's questions were answered, and C1 to C7 were agreed on 30 Nov 2026.

## Changes after acceptance
- 30 Nov 2026, Lakshay: HEIC/HEIF photos moved into scope (C6 reversed). R1, N3, N6, the files list, the tests and section 6 were updated to match.
- 30 Nov 2026, Lakshay: the PNG and HEIC cap went from 24 to 25 megapixels (N3), because an iPhone's "24 MP" photo is 24.47 million pixels. The resource check showed it fits (371 MB peak out of 512).
