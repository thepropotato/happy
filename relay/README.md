# Happy's relay

Passes sealed messages between Happy on a computer and the Happy app on a phone, since a phone cannot reach a computer directly. Every computer has a room of its own, named after a secret only that computer holds. What goes through is encrypted between the phone and the computer, so the relay sees only that something passed, when, and from which addresses.

A request for a computer that is asleep is held, still sealed, for ten minutes and then dropped. Nothing else is stored.

Run it here with `npm install && npm run dev`, and point Happy at it with `HAPPY_RELAY=ws://127.0.0.1:8787`. `npx wrangler login` once, then `npm run deploy`, puts it on Cloudflare; its free plan is enough. The address it prints goes in `RELAY` in `happy/integrations/phone.py`.
