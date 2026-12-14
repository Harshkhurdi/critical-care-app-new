# Scoped Public Intermediate CA Bundles

This directory stores official public intermediate CA certificates (PEM format) for procurement hosts whose TLS servers omit an AIA intermediate certificate while presenting a valid, unexpired leaf certificate signed by a trusted public root CA.

## Policy

- **Never** disable TLS verification (`CERT_NONE` or `check_hostname = False`).
- Only store official public intermediate certificates fetched from a trusted CA's AIA (`caIssuers`) URL.
- Every bundle is scoped strictly to named hosts via `public_http.register_scoped_ca_bundle(host, "file.pem")` or `HttpProfile(ca_bundle_files=("file.pem",))`, and logs an audit message whenever used.

## Live TLS Diagnostics (2026-12-13)

- **`slbsgmchmandi.com` (`www.slbsgmchmandi.com`)**:
  - `openssl s_client` result: `verify error:num=18:self signed certificate` and `verify error:num=10:certificate has expired` (`subject=/CN=slbsgmchmandi.com`, `issuer=/CN=slbsgmchmandi.com`, `notAfter=May 22 13:03:58 2022 GMT`).
  - **Disposition**: Cannot be verified legitimately with any public intermediate CA. Remains strictly rejected (`TLS_VERIFICATION_FAILED`).
- **`phsc.punjab.gov.in`**:
  - `openssl s_client` result: Valid leaf cert (`CN=*.punjab.gov.in`, valid `Dec 20 2025` to `Jan 20 2027`) with complete intermediate chain (`GeoTrust TLS RSA CA G1` -> `DigiCert Global Root G2`, `Verify return code: 0 (ok)`).
  - Python 3.12 / OpenSSL 3.5.6 result: `SSLError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy renegotiation disabled` (server does not advertise RFC 5746 secure renegotiation).
  - **Disposition**: Not a missing intermediate certificate issue; no PEM bundle added.
