"""Read only the approved pizza/Galway enquiry; return encrypted evidence only."""
import email
from email import policy
import hashlib
import imaplib
import io
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import unicodedata
import zipfile

ALLOWED = {'.pdf', '.png', '.jpg', '.jpeg', '.heic', '.xlsx', '.xls', '.csv', '.txt', '.docx'}
MAX_MESSAGE = 18 * 1024 * 1024
MAX_TOTAL = 40 * 1024 * 1024


def text_body(msg):
    chunks = [str(msg.get('Subject', ''))]
    for part in msg.walk():
        if part.get_content_maintype() == 'text' and not part.get_filename():
            raw = part.get_payload(decode=True) or b''
            chunks.append(raw.decode(part.get_content_charset() or 'utf-8', errors='replace'))
    return '\n'.join(chunks)


def matches(msg):
    value = ''.join(c for c in unicodedata.normalize('NFKD', text_body(msg)).casefold() if not unicodedata.combining(c))
    return 'pizza' in value and ('galway' in value or 'h91anh9' in re.sub(r'\s', '', value))


def collect(msg, uid):
    files = []
    attachments = []
    for part in msg.walk():
        original = part.get_filename()
        if not original:
            continue
        suffix = Path(original.replace('\\', '/')).suffix.lower()
        raw = part.get_payload(decode=True) or b''
        if suffix not in ALLOWED or len(raw) > 12 * 1024 * 1024:
            continue
        name = f'{uid}-attachment-{len(files)+1}{suffix}'
        files.append((name, raw))
        attachments.append({'original_name': original, 'stored_name': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
    return {'uid': uid, 'from': str(msg.get('From', '')), 'date': str(msg.get('Date', '')), 'subject': str(msg.get('Subject', '')), 'body': text_body(msg), 'attachments': attachments}, files


def run():
    root = Path(os.environ['RUNNER_TEMP']) / 'transport-enquiry'
    root.mkdir(mode=0o700, exist_ok=True)
    cert = root / 'public.crt'
    cert.write_text(os.environ['ENQUIRY_CERT_PEM'])
    subprocess.run(['openssl', 'x509', '-in', str(cert), '-noout', '-checkend', '0'], check=True, capture_output=True, timeout=15)
    client = imaplib.IMAP4_SSL('ssl0.ovh.net', ssl_context=ssl.create_default_context(), timeout=30)
    records, files, total = [], [], 0
    try:
        client.login('contact@13urgent.fr', os.environ['CONTACT_MAIL_PASSWORD'])
        status, _ = client.select('INBOX', readonly=True)
        if status != 'OK':
            raise RuntimeError('mailbox_unavailable')
        ids = set()
        for term in ('pizza', 'Galway', 'H91ANH9'):
            status, data = client.uid('search', None, 'SINCE', '01-Dec-2026', 'TEXT', term)
            if status != 'OK':
                raise RuntimeError('search_failed')
            ids.update((data[0] or b'').split())
        for uid in sorted(ids, key=int)[-12:]:
            status, data = client.uid('fetch', uid, '(RFC822.SIZE)')
            size = re.search(rb'RFC822.SIZE (\d+)', b' '.join(x for x in data if isinstance(x, bytes)))
            if status != 'OK' or not size or int(size[1]) > MAX_MESSAGE:
                continue
            status, data = client.uid('fetch', uid, '(BODY.PEEK[])')
            if status != 'OK':
                continue
            raw = next((x[1] for x in data if isinstance(x, tuple)), b'')
            if len(raw) > MAX_MESSAGE:
                continue
            msg = email.message_from_bytes(raw, policy=policy.default)
            if not matches(msg):
                continue
            metadata, attached = collect(msg, uid.decode())
            total += sum(len(content) for _, content in attached)
            if total > MAX_TOTAL:
                raise RuntimeError('evidence_too_large')
            records.append(metadata)
            files.extend(attached)
    finally:
        try:
            client.logout()
        except Exception:
            pass
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('metadata.json', json.dumps({'messages': records}, ensure_ascii=False))
        for name, raw in files:
            archive.writestr(name, raw)
    result = subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-aes256', '-outform', 'DER', '-out', str(root / 'transport-enquiry.cms'), str(cert)], input=buffer.getvalue(), capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError('encryption_failed')
    print(json.dumps({'status': 'encrypted_evidence_ready', 'matched_messages': len(records), 'attachments': len(files), 'mailbox_read_only': True}))


if __name__ == '__main__':
    try:
        run()
    except Exception:
        print(json.dumps({'status': 'blocked', 'error': 'targeted_enquiry_read_failed'}))
        raise SystemExit(2)
