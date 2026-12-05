# Market Radar — Buyer Due-Diligence Checklist

## Intellectual property

- Confirm the seller's ownership of each original source file and design asset.
- Identify any contributions from collaborators and obtain written assignments where needed.
- Review commit history for copied, adapted, generated, or third-party code.
- Inventory all frontend and backend dependencies and their licences.
- Review icon, font, image, and other asset licences.
- Confirm whether the Market Radar name and branding are available for transfer.
- Execute a separate written IP assignment that names the exact commit and included assets.

The repository currently has no project-level licence file. Its public visibility does not grant the buyer a licence or establish that every dependency can be transferred without conditions.

## Data and provider rights

- Review the terms of every RSS publisher, public website, calendar provider, exchange, and discovery service.
- Confirm that the buyer may continue each integration for the intended commercial use.
- Do not assume the buyer acquires news-content redistribution rights.
- Recreate provider accounts and API credentials under the buyer's control.
- Confirm rate limits, attribution requirements, caching rules, and commercial-use restrictions.

## Security

- Run a secret scan across the current repository and its history.
- Rotate any credential that has ever been committed or shared.
- Verify that production secrets exist only in the host's secret store.
- Review API authentication, CORS, request validation, and write endpoints.
- Review dependency vulnerabilities and update packages before production handover.
- Confirm that logs do not expose credentials or private user data.

## Reliability

- Verify that the frontend and backend are both reachable.
- Confirm that the backend uses persistent storage.
- Test restart and recovery behaviour.
- Test SSE reconnect and duplicate-event handling.
- Test source-specific failure, rate limiting, and backoff.
- Verify calendar timestamps, timezone conversion, and release actuals against original sources.
- Measure source-to-detection latency separately from backend-to-browser delivery latency.
- Record a baseline of source freshness and error rates.

## Commercial readiness

- No revenue, paying users, customer contracts, or retention metrics were verified in this code audit.
- No customer account system or billing system was verified.
- A buyer should price the asset as source code and product infrastructure unless independent evidence supports a business valuation.
- Any support, migration, or post-sale maintenance should be separately scoped and priced.

## Handover checklist

- [ ] Agreed purchase price and payment terms.
- [ ] Signed IP assignment and exclusions schedule.
- [ ] Exact commit SHA and repository snapshot recorded.
- [ ] New buyer-owned provider credentials configured.
- [ ] Hosting and domain ownership responsibilities documented.
- [ ] Build and deployment instructions verified by the buyer.
- [ ] Tests and acceptance checks run by both parties.
- [ ] Secrets removed from deliverables and rotated where necessary.
- [ ] Screenshot pack and live demo verified.
- [ ] Repository and deployment access transferred only after payment conditions are met.
