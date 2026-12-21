# Payment Bot (Razorpay UPI QR, live countdown, automatic "paid")

User taps a plan -> bot creates a single-use Razorpay UPI QR for the exact plan price and sends it
with a 15-minute countdown -> user pays -> bot detects it automatically (webhook + 30s polling),
the QR message turns into a receipt, the plan activates in MongoDB and the user gets the confirmation.
The separate **link bot** reads the subscription from the shared MongoDB.

## Needs (Razorpay mode)
- Razorpay **LIVE** keys. QR codes need an activated account (website/app verification done).
  If creating a QR fails with "The requested URL was not found" the log prints a hint: the QR Codes API
  is not available for your keys (test mode) or not enabled on the account - ask Razorpay support.
- A webhook is optional but instant: Dashboard -> Settings -> Webhooks -> add
  `https://YOUR_DOMAIN/razorpay/webhook`, same secret as `RAZORPAY_WEBHOOK_SECRET`,
  event **qr_code.credited**. Without a public URL the 30-second polling (`POLL_QR=true`) still detects payments.

## Payment Link mode (brand name on Razorpay's page)
Set `RAZORPAY_FLOW=link` and `BRAND_NAME=Your Brand` in `.env`. Instead of a QR picture the user gets a
message with a **Pay** button that opens a Razorpay Payment Link (`options.checkout.name` = `BRAND_NAME`).
Countdown, Check Payment Status, Pay Manually, Cancel, auto-detection and the "Plan Update" message work as before.
- Webhook (optional): also enable event **payment_link.paid** (polling every `POLL_INTERVAL_SECONDS` works without it).
- Razorpay requires a link to live >= 15 min; the bot still expires the order after `ORDER_VALIDITY_MINUTES`
  and cancels the link on Razorpay at that moment, so it can't be paid late.
- `BRAND_NAME` only changes Razorpay's page. The name inside the user's UPI app comes from your UPI/merchant
  registration, so test with a Rs 1 plan first. `RAZORPAY_FLOW=qr` restores the old behaviour.

## Setup
1. `python -m venv venv && source venv/bin/activate && pip install -r requirements.txt`
2. `cp .env.example .env` and fill it in (same `MONGO_URI`/`MONGO_DB` as the link bot)
3. Default plans are ₹1 for 1 day, ₹25 for 28 days, and ₹49 for 56 days.
   Admins can use `/admin` to set a 0–99% discount for plans above ₹1, or reset it to 0%.
   The discount is stored in MongoDB and affects new orders; existing orders keep their original price.
4. Run (single worker): `uvicorn main:app --host 0.0.0.0 --port 8000`

## What the user sees
1. `/start` -> plan list with buttons.
2. Tap a plan -> the SAME message instantly becomes "Generating QR..." with no buttons (nothing left to
   tap twice; a second tap from the same user is also ignored server-side) -> then that message turns into the QR photo
   (only the QR, cropped from Razorpay's picture) with User / Amount / Duration / Plan Name / live Time Left.
3. Buttons: Check Payment Status, Pay Manually (If Failed) -> support instructions + admin alert, Cancel.
4. Paid, cancelled or expired -> the QR message is deleted. Paid sends the pinned "Plan Update" message.
Set `SUPPORT_USERNAME` in `.env` for `/paysupport` and the manual-payment button.

## Buttons on the QR message
- **Check Payment Status**: checks Razorpay immediately.  **Cancel**: closes the QR.
- Taking another plan closes the previous QR so only one can be paid at a time.
- Money that arrives just after expiry/cancel still activates the plan (the payment is real).

## Safety
- Amount must equal the plan price or the payment is ignored. One payment can never activate twice.
- `/grant <telegram_id> <plan_key>` (admins) activates a plan manually.
- The ₹1 plan is excluded from percentage discounts; discounted prices are rounded to the nearest rupee and never below ₹1.

## No Razorpay? Set PAYMENT_MODE=upi_sms
Uses your own UPI ID: the QR is generated locally with a unique amount (e.g. Rs 49.37) and your phone
forwards the bank "credited" SMS to `POST /sms/notify?secret=...`. Same countdown, same auto-detect.
Needs `UPI_ID` and `SMS_WEBHOOK_SECRET` in `.env`. Test with:
    curl -X POST "http://localhost:8000/sms/notify" -H "X-Webhook-Secret: SECRET" \
         -H "Content-Type: application/json" -d '{"text":"Rs 49.37 credited UPI Ref 123456789012"}'
