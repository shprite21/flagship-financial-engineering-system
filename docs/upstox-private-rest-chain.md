# Private Upstox NIFTY options REST capture

This local Python command is an owner-operated read-only adapter, not a Monument browser endpoint or acceptance that trading data is ready. This code was verified on fictional golden data and mocked HTTPS only. No account, token, subscription or authenticated provider response was checked.

## Usage and rights

[Upstox's API usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/) allows the account owner to store data locally, retain it privately, use it for private backtests/research, and paper trade with virtual capital for their own private use. It does not allow showing the data to platform users or distributing it to third parties. This command stores only normalized data in the specified private directory; it does not authorize sharing the archive, feeding a hosted app, exporting quotes to another user, or promoting a workflow to paper/live execution.

From your own computer’s terminal in `apps/engine`, try offline first:

```sh
python -m data.upstox_private_chain fixture
```

For an owner-operated run, get the read-only [Upstox Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/) directly on the Upstox site. Their documentation lists the Option Chain category without a static-IP requirement. Use a hidden local prompt, or set `FES_UPSTOX_ANALYTICS_TOKEN` through a local secret manager before launching. Never pass a token argument, paste tokens into chat, write them in FES configuration, or commit them. Nothing here logs in, creates a token or changes Upstox settings.

Create an existing owner-only, non-synced local directory outside any Git checkout. On Windows, use a local NTFS folder with an owner-only ACL; `--confirm-owner-private` records the operator’s confirmation, **not** a machine-verified Windows ACL check. Do not use a UNC path, a junction, a symlink or a synchronized/cloud folder. On POSIX, use a directory owned by your account with mode 0700. The command checks for symlink/reparse ancestors, Git roots and the applicable local directory conditions. Publication requires local hard-link support.

```sh
# Replace EXPLICIT-DATE with a dated, unexpired listed NIFTY expiry, YYYY-MM-DD.
python -m data.upstox_private_chain capture --expiry EXPLICIT-DATE --private-dir /owner/private/fes-upstox --confirm-owner-private
python -m data.upstox_private_chain check --file /owner/private/fes-upstox/upstox-nifty-rest-EXPLICIT-DATE-ID.json
```

The console prints a **redacted receipt** only: local HTTP clock scope, requested date, artifact ID, classification and reconciliation counts. It does not print strikes, instrument IDs, bid/ask, sizes, returned payloads or tokens. `check` verifies the normalized file's canonical content identity and internal consistency; it does not recontact Upstox or authenticate the file's origin. The `fixture` command prints only a fictional receipt. All receipts keep execution disabled. Only the redacted receipt, never the normalized quote file, may be opened in a private local diagnostic view.

## Data boundary

One explicit invocation does a maximum of two sequential, narrow HTTPS GET requests on `api.upstox.com` for `NSE_INDEX|Nifty 50`: first [option contracts](https://upstox.com/developer/api-documentation/get-option-contracts/), then [option chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/) for the exact same date. No generic URL, implicit expiry roll, proxy, redirect, retry, polling, raw payload archive or account/order endpoint. The two-response receipt records local request-start and complete-body receipt UTC times. Nothing in the REST contract establishes a per-quote exchange timestamp, exchange sequence, age, sync across strikes, executable book, fill or order eligibility. No time or sequence is invented. Review [provider rate limits](https://upstox.com/developer/api-documentation/rate-limiting/) before multiple independent captures.

The normalized archive keeps an instrument key, expiry, strike, side, lot fields and raw provider tick size, plus the named quote and activity fields. It verifies that each chain leg resolves to the same dated instrument/side/strike in the preceding contract response. Missing legs and unavailable, locked or crossed books remain visible in coverage without being promoted. Provider-native size/volume/open interest are not asserted to be lots; the documentation's contract tick unit is not used to infer off-tick execution eligibility. Provider Greeks and timestamps outside the documented chain schema are not consumed. Underlying spot fields remain row-specific rather than silently fabricating a coherent chain-wide market cut.
