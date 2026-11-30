# Intent: Read rejection letters that arrive as photos or scans
Author: Lakshay. Status: accepted.

## Problem
Rejection letters don't always come as a clean PDF. Many people get theirs as a photo on WhatsApp, a picture taken with a phone, or a scanned PDF from the hospital or TPA desk.

Insurithm can only read text PDFs and text files today:
- A photo (JPG or PNG) is refused: "That doesn't look like a text file or a PDF."
- A scanned PDF is refused: "No readable text was found in that file. If it is a scan or a photo, paste the text instead."

So the people who most need help have to type the whole letter by hand first. That's slow and easy to get wrong, and a wrong date, amount or clause number gives a wrong deadline or a wrong appeal. Many will just give up at this step.

## Proposed outcome
- A person can upload a phone photo or a scanned PDF of their letter the same way they upload a text PDF today.
- A letter is usually one page but can be more, so a person can upload several photos for one letter (page 1, page 2, ...).
- Insurithm shows the text it read in the letter box. The person checks it, fixes anything that's wrong, and then runs the review as usual.
- If the picture is too blurry, dark or cut off to read, Insurithm says so plainly and asks for a clearer photo. It never guesses.
- Text PDFs keep working exactly as they do now.

How we'll know it worked: for the sample letters, the dates, amounts, clause numbers and appeal window read from a photo or scan match the ones read from the text version.

## Affected users and systems
- Users: policyholders, and family members helping them, whose letter is a photo or a scan.
- Systems: the upload on the web page, the `POST /extract-letter` endpoint, the PDF reader (`pdf_text.py`), the test suite, and the deployment on Render.

## Constraints
- A rejection letter has health and personal details. Uploaded letters are still not stored, the same as today.
- The photo or scan never leaves our own server. It is not sent to Gemini or any other outside service to be read. Only the text the person has checked and confirmed goes on to the review, the same way typed text does today.
- English letters only.
- Uploads are untrusted files. Keep the current safety rules: size and page limits (5 MB, 30 pages), a separate process and a time limit.
- It has to run on what the project uses now: the Gemini free tier and the Render free plan.
- The person always sees and confirms the text before it's used. Nothing read from a picture goes into the review unchecked.
- Out of scope for this intent: scanned policy documents, handwritten notes on the letter, letters in other languages, and translation.

## Open questions
None left. Answered on 30 Nov 2026:
1. Send the photo to Gemini to be read? No. It isn't safe enough, so reading happens on our own server.
2. Languages? English only.
3. Several photos for one letter? Yes. The number of pages isn't fixed. Usually one, sometimes more.
