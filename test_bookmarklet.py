#!/usr/bin/env python3
"""
Tests for the bookmarklet, preview escaping, front matter and image download.

Runs the real app and a sample page on localhost, and drives them with Chromium.
"""

import json
import os
import re
import threading
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.parse import quote, unquote

os.environ['DEBUG_MODE'] = 'false'
os.environ['LINK_POSTER_TOKEN'] = 'test-token'
os.environ['FLASK_SECRET_KEY'] = 'test-secret'

from flask import Flask, Response
from PIL import Image
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

import app as poster

site = Flask('sample_site')

PAGE = '''<!DOCTYPE html><html><head><title>Tab title</title>
<meta property="og:title" content='A "quoted" title'>
<meta property="og:url" content="/article">
<meta property="og:image" content="/img/1200x630.png"></head>
<body><p id="quote">She said "yes" &amp; left.</p>
<img src="/img/32x32.png"><img src="/img/400x300.png"><img src="/img/800x600.png">
<img src="/img/1x1.png" data-src="/img/lazy.jpg"><img src="/logo.svg" width="500"></body></html>'''


@site.route('/article')
@site.route('/other')
def article():
    # The strictest policy: Encore's form-based bookmarklet can't get past this one
    return Response(PAGE, headers={'Content-Security-Policy': "form-action 'none'"},
                    mimetype='text/html')


@site.route('/plain')
def plain():
    return '<title>No pictures</title><p>Hi</p>'


@site.route('/img/<int:w>x<int:h>.png')
def image(w, h):
    out = BytesIO()
    Image.new('RGB', (w, h), 'teal').save(out, 'PNG')
    return Response(out.getvalue(), mimetype='image/png')


def serve(wsgi):
    server = make_server('127.0.0.1', 0, wsgi, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{server.server_port}'


def login(page, base):
    page.goto(base)
    page.fill('#token', 'test-token')
    page.click('#loginForm button')
    page.wait_for_selector('#linkForm')


def send(page, url, code, select=None):
    """Run the bookmarklet on a page and return the tab it opens."""
    page.goto(url)
    if select:
        page.evaluate('s => getSelection().selectAllChildren(document.querySelector(s))', select)
    with page.expect_popup() as popup:
        page.evaluate(code)
    popup.value.wait_for_load_state()
    return popup.value


def grid(tab):
    return [re.sub(r'^https?://[^/]+', '', u) for u in
            tab.eval_on_selector_all('#imageGrid input', 'els => els.map(e => e.value)')]


def test_browser():
    base, other = serve(poster.app), serve(site)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        login(page, base)
        href = page.get_attribute('#bookmarkletLink', 'href')
        assert href.startswith('javascript:')
        code = unquote(href.removeprefix('javascript:'))

        # Fills the form, biggest images first, with the selection as the excerpt
        tab = send(page, other + '/article', code, '#quote')
        assert tab.input_value('#url') == other + '/article'
        assert tab.input_value('#title') == 'A "quoted" title'
        assert tab.input_value('#excerpt') == 'She said "yes" & left.'
        assert grid(tab) == ['/img/1200x630.png', '/img/800x600.png', '/img/400x300.png', '/img/lazy.jpg']
        assert '#data' not in tab.url
        assert tab.evaluate('window.opener') is None

        # og: tags left over from another page are ignored
        tab = send(page, other + '/other', code)
        assert tab.input_value('#title') == 'Tab title'
        assert grid(tab)[0] == '/img/800x600.png'

        # No images: offers the box for pasting one
        tab = send(page, other + '/plain', code)
        assert tab.is_visible('#manualImageUrl')

        # When the browser blocks the new tab, it uses the current one
        page.goto(other + '/article')
        page.evaluate('window.open = () => null')
        page.evaluate(code)
        page.wait_for_selector('#linkForm')
        assert page.input_value('#title') == 'A "quoted" title'

        # Signed out: the page is still there after login
        fresh = browser.new_context().new_page()
        tab = send(fresh, other + '/article', code)
        tab.fill('#token', 'test-token')
        tab.click('#loginForm button')
        tab.wait_for_selector('#linkForm')
        assert tab.input_value('#title') == 'A "quoted" title'

        # A hostile link can't run code through the preview, or fill in a non-web URL
        evil = '"><img src=x onerror="window.hacked=1">'
        link = {'url': 'https://example.com/' + evil, 'title': evil, 'excerpt': evil,
                'images': ['https://example.com/x' + evil, 'javascript:1']}
        page.goto('about:blank')
        page.goto(base + '/#data=' + quote(json.dumps(link)))
        page.fill('#source', evil)
        assert page.locator('.image-option').count() == 1
        page.click('.image-option')
        page.click('#previewButton')
        page.wait_for_timeout(500)
        assert page.evaluate('window.hacked') is None
        assert page.locator('#previewContent img').count() == 1
        page.goto('about:blank')
        page.goto(base + '/#data=' + quote(json.dumps({'url': 'javascript:alert(1)'})))
        assert page.input_value('#url') == ''
        assert page.locator('.alert-error').count() == 1
        browser.close()


def test_front_matter_quotes():
    with patch.object(poster, 'DEBUG_MODE', True):
        made = poster.app.test_client().post('/create-post', json={
            'url': 'https://example.com/a', 'title': 'A "quoted" \\ title', 'source': 'example.com',
            'excerpt': 'She said "yes"\nand left \U0001f600'}).json['debug_content']
    fields = dict(line.split(': ', 1) for line in made.split('---')[1].strip().splitlines())
    assert json.loads(fields['title']) == 'A "quoted" \\ title'
    assert json.loads(fields['excerpt']) == 'She said "yes"\nand left \U0001f600'
    assert fields['externalLink'] == '"https://example.com/a"'


def test_image_download():
    out = BytesIO()
    Image.new('P', (40, 40)).save(out, 'GIF')
    with patch.object(poster.requests, 'get', return_value=MagicMock(content=out.getvalue())) as get:
        data = poster.download_and_process_image('https://cdn.example/x', 'x.jpg', 'https://example.com/é#top')
    assert Image.open(BytesIO(data)).format == 'JPEG'
    headers = get.call_args.kwargs['headers']
    assert headers['Referer'] == 'https://example.com/%C3%A9'
    assert headers['User-Agent'].startswith('Mozilla/')


if __name__ == '__main__':
    for test in (test_front_matter_quotes, test_image_download, test_browser):
        test()
        print(f'✅ {test.__name__}')
