# Athena Studio — authentication preview

Captured from the running Studio in Chromium with an isolated SQLite test
database. These screenshots contain only a synthetic test account. The loading
image uses a deliberately delayed test response; production requests are not
delayed.

| View | Screenshot |
| --- | --- |
| Desktop, 1440 × 900 | [Desktop](owl-1440x900.jpg) |
| Desktop, 1024 × 768 | [Compact desktop](desktop-1024x768.jpg) |
| Mobile, 390 × 844 | [Mobile](owl-390x844.jpg) |
| Incorrect credentials | [Authentication error](incorrect-credentials.jpg) |
| Loading | [Pending request](loading.jpg) |
| Server unavailable | [Connection error](server-unavailable.jpg) |
| Account creation | [Registration](create-account.jpg) |
| Password recovery | [Recovery](password-recovery.jpg) |

The 1440 × 900 and 390 × 844 captures retain the original owl with corrected scene blending. Other captures are from the earlier layout.

The registration screenshot reflects the local test instance's password policy.
The public source retains its existing policy. Recovery still uses the
host-side reset documented in [Studio](../../STUDIO.md#account-and-access).
