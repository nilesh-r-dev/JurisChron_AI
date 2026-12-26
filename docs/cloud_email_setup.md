# JurisChron branded authentication email setup

This does not change any existing account ID or password. Google-only users can
sign in with Google, click their profile avatar, and select **Set or change
password** to add a separate JurisChron password to the same account.

## Supabase (production)
- Authentication → URL Configuration: Site URL is `https://jurischron-ai.vercel.app`.
- Keep the existing OAuth redirect and add the exact recovery redirect
  `https://jurischron-ai.vercel.app/?jc_auth=reset`.
- Keep email confirmation enabled. Do not turn off security controls.
- Authentication → Emails → Templates: use the following branded subjects and HTML.
- Configure authenticated SMTP for real user delivery. The built-in mailer is
  restricted and is not suitable for production users.

### Reset password

Subject: JurisChron AI — Reset your password

```html
<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:28px;color:#173044;border:1px solid #dbe8ec;border-radius:14px">
  <div style="font-size:20px;font-weight:bold;color:#183d52">JurisChron AI</div>
  <h2>Reset your password</h2>
  <p>Use the recovery code below in JurisChron to securely choose a new password.</p>
  <p style="font-size:28px;font-weight:bold;letter-spacing:5px">{{ .Token }}</p>
  <p>Or use this link in the browser where you requested the reset:</p>
  <p><a href="{{ .ConfirmationURL }}" style="color:#176b91">Reset JurisChron password</a></p>
  <p>If you did not request this, ignore this message. Never share your recovery code or password.</p>
</div>
```

### Confirm signup

Subject: JurisChron AI — Verify your email

```html
<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:28px;color:#173044;border:1px solid #dbe8ec;border-radius:14px">
 <div style="font-size:20px;font-weight:bold;color:#183d52">JurisChron AI</div>
 <h2>Verify your email</h2>
 <p>Complete registration by confirming your email address in the browser where you created the account.</p>
 <p><a href="{{ .ConfirmationURL }}" style="color:#176b91">Confirm your JurisChron account</a></p>
 <p>If you did not request an account, ignore this email.</p>
</div>
```

## Optional login alerts (free sender service, no raw SMTP from Render)
Create a verified sender named **JurisChron AI** in Brevo. A free/public-domain
sender can be rewritten by Brevo for deliverability. Configure the same verified
sender and Brevo SMTP credentials in Supabase custom SMTP, using the provider's
current server, port, login and SMTP key. Do not use the API key as the SMTP key.
Only enter credentials in the providers' secure environment/settings forms.

Render backend environment variables (server-side only):
- `JC_MAIL_FROM_EMAIL`: verified sender address.
- `JC_MAIL_API_KEY`: Brevo API key with transactional mail capability.

Save and deploy once. Render sends email via the Brevo HTTPS API, since free
Render does not support the common SMTP ports. No email is sent before this
configuration. The verified-account endpoint uses the active recent Supabase
session, sends only to its verified email, and reserves a single send per
session with hourly/daily bounds. Failure never blocks a successful login.
Never store an API or SMTP key in Git, any frontend variable, or chat.

Migration `backend/cloud_login_notices.sql` creates only the private
notification-deduplication table; verify forced RLS and revoked access for
anon, authenticated and service_role. No original account or case rows change.
