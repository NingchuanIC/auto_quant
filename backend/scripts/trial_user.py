"""Create or reset a trial account without placing its password in shell history."""
import argparse
import getpass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.trial_auth import TrialAuth
from app.core.config import STATE_ROOT

parser = argparse.ArgumentParser()
parser.add_argument('username')
parser.add_argument('--disable', action='store_true', help='Disable login without deleting account data')
args = parser.parse_args()
auth = TrialAuth(STATE_ROOT / 'trial' / 'users.json')
if args.disable:
    auth.disable(args.username)
    print('Account disabled; research data was retained.')
    raise SystemExit(0)
password = getpass.getpass('Password (at least 12 characters): ')
confirm = getpass.getpass('Repeat password: ')
if password != confirm: raise SystemExit('Passwords do not match')
auth.set_password(args.username, password)
print('Account saved; previous sessions are revoked.')
