"""Private local Google OAuth and email configuration; no credentials on stdout."""
import getpass
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / '.env.auth.json'  # ignored by Git and excluded from Docker builds
KEYS = ('ATHENA_PUBLIC_ORIGIN', 'ATHENA_GOOGLE_CLIENT_ID', 'ATHENA_GOOGLE_CLIENT_SECRET',
        'ATHENA_SMTP_HOST', 'ATHENA_SMTP_PORT', 'ATHENA_SMTP_MODE', 'ATHENA_SMTP_FROM',
        'ATHENA_SMTP_USER', 'ATHENA_SMTP_PASSWORD')


def read_config():
    if CONFIG.is_symlink():
        raise ValueError('Refusing to read a symlink as the authentication configuration.')
    if not CONFIG.exists():
        return {}
    if not CONFIG.is_file() or stat.S_IMODE(CONFIG.stat().st_mode) & 0o077:
        raise ValueError('Authentication configuration must be private. Run chmod 600 .env.auth.json.')
    data = json.loads(CONFIG.read_text())
    if not isinstance(data, dict) or any(k not in KEYS or not isinstance(v, str) or '\x00' in v for k, v in data.items()):
        raise ValueError('Invalid authentication configuration.')
    return data


def effective():
    return {**read_config(), **{k: os.environ[k] for k in KEYS if k in os.environ}}


def save_config(data):
    # Atomic replacement; secrets never appear in the shell command or logs.
    fd, name = tempfile.mkstemp(prefix='.env.auth-', dir=ROOT)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f, indent=2)
            f.write('\n')
        os.replace(name, CONFIG)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def ask(label, default=''):
    return input(f'{label}' + (f' [{default}]' if default else '') + ': ').strip() or default


def secret(label, current=''):
    return getpass.getpass(label + (' (Enter to keep existing)' if current else '') + ': ').strip() or current


def configure():
    data = read_config()
    port = os.environ.get('ATHENA_STUDIO_PORT', '8010')
    origin = ask('Studio origin', data.get('ATHENA_PUBLIC_ORIGIN', f'http://127.0.0.1:{port}')).rstrip('/')
    u = urlsplit(origin)
    if u.scheme not in ('http', 'https') or u.hostname not in ('127.0.0.1', 'localhost') or u.username or u.password or u.path or u.query or u.fragment or u.port != int(port):
        raise ValueError(f'Use a loopback origin matching the Studio port ({port}). For production use deploy/production.env.')
    data['ATHENA_PUBLIC_ORIGIN'] = origin
    print('\nGoogle Cloud Console: https://console.cloud.google.com/auth/clients')
    print('Create a Web application OAuth client with this authorized redirect URI:')
    print(f'{origin}/studio-api/google/callback\n')
    if ask('Configure Google sign-in? (y/n)', 'y').lower() == 'y':
        cid = ask('Google client ID', data.get('ATHENA_GOOGLE_CLIENT_ID', ''))
        if not cid.endswith('.apps.googleusercontent.com'):
            raise ValueError('Enter the web OAuth client ID supplied by Google.')
        value = secret('Google client secret', data.get('ATHENA_GOOGLE_CLIENT_SECRET', ''))
        if not value:
            raise ValueError('A Google client secret is required.')
        data.update(ATHENA_GOOGLE_CLIENT_ID=cid, ATHENA_GOOGLE_CLIENT_SECRET=value)
    if ask('Configure SMTP verification and recovery? (y/n)', 'y').lower() == 'y':
        print('For Gmail use an app password (not your normal Google password).')
        host = ask('SMTP host', data.get('ATHENA_SMTP_HOST', 'smtp.gmail.com'))
        mode = ask('TLS mode (starttls or ssl)', data.get('ATHENA_SMTP_MODE', 'starttls')).lower()
        if mode not in ('starttls', 'ssl'):
            raise ValueError('Select starttls or ssl.')
        smtp_port = int(ask('SMTP port', data.get('ATHENA_SMTP_PORT', '465' if mode == 'ssl' else '587')))
        if not 1 <= smtp_port <= 65535:
            raise ValueError('Invalid SMTP port.')
        sender = ask('Sender email', data.get('ATHENA_SMTP_FROM', ''))
        if '@' not in sender:
            raise ValueError('Enter a sender email address.')
        user = ask('SMTP username', data.get('ATHENA_SMTP_USER', sender))
        password = secret('SMTP app password', data.get('ATHENA_SMTP_PASSWORD', ''))
        if user and not password:
            raise ValueError('SMTP authentication needs a password.')
        if host == 'smtp.gmail.com':
            password = password.replace(' ', '')
        data.update(ATHENA_SMTP_HOST=host, ATHENA_SMTP_MODE=mode, ATHENA_SMTP_PORT=str(smtp_port),
                    ATHENA_SMTP_FROM=sender, ATHENA_SMTP_USER=user, ATHENA_SMTP_PASSWORD=password)
    save_config(data)
    print('\nConfiguration saved privately. Restart with bash start-studio.sh and open the exact origin above.')


def show_status(data):
    origin = data.get('ATHENA_PUBLIC_ORIGIN', '')
    google = all(data.get(k) for k in ('ATHENA_PUBLIC_ORIGIN', 'ATHENA_GOOGLE_CLIENT_ID', 'ATHENA_GOOGLE_CLIENT_SECRET'))
    mail = all(data.get(k) for k in ('ATHENA_PUBLIC_ORIGIN', 'ATHENA_SMTP_HOST', 'ATHENA_SMTP_FROM'))
    print('Google sign-in:', 'configured' if google else 'not configured', flush=True)
    print('Email verification/recovery:', 'configured' if mail else 'not configured', flush=True)
    if origin:
        print('Studio origin:', origin, flush=True)


if __name__ == '__main__':
    try:
        if len(sys.argv) > 2 and sys.argv[1] == '--run':
            env = {**os.environ, **effective()}
            show_status(env)
            os.execvpe(sys.argv[2], sys.argv[2:], env)
        elif sys.argv[1:] == ['--check']:
            show_status(effective())
        elif not sys.argv[1:]:
            configure()
        else:
            raise ValueError('Use configure_auth.py [--check]')
    except (ValueError, OSError, EOFError) as exc:
        # Do not print malformed JSON or credential values in exceptions.
        print('Authentication setup failed. Check the inputs and private configuration file.', file=sys.stderr)
        if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
            print(str(exc), file=sys.stderr)
        sys.exit(1)
