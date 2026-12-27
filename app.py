import os
import re
import json
import requests
import logging
import time
from datetime import datetime, timedelta
from flask import Flask, render_template_string, request, jsonify, session
from PIL import Image
from io import BytesIO
import urllib.parse
from bs4 import BeautifulSoup
from werkzeug.utils import secure_filename
import base64
from github import Github, InputGitTreeElement
import secrets
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

# Load environment variables from .env file
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('hugo_post.log', mode='a')
    ]
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', secrets.token_hex(32))
app.permanent_session_lifetime = timedelta(days=180)
# A link can prefill the form, so other sites must not be able to show the
# signed-in app in a frame and trick a click on Create Post.
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# Configuration
API_TOKEN = os.environ.get('LINK_POSTER_TOKEN', 'change-this-token-in-production')
GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN')
GITHUB_REPO = os.environ.get('GITHUB_REPO', 'your-username/your-repo')
MAX_IMAGE_WIDTH = 1200
JPEG_QUALITY = 85
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
DEBUG_MODE = os.environ.get('DEBUG_MODE', 'false').lower() == 'true'

# HTML Template
HTML_TEMPLATE = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Hugo Link Poster</title>
    <style>
        :root {
            --bg-color: #f5f5f5;
            --container-bg: white;
            --text-color: #333;
            --text-secondary: #555;
            --text-muted: #666;
            --border-color: #ddd;
            --border-light: #e0e0e0;
            --primary-color: #3498db;
            --primary-hover: #2980b9;
            --danger-color: #e74c3c;
            --danger-hover: #c0392b;
            --success-bg: #d4edda;
            --success-color: #155724;
            --success-border: #c3e6cb;
            --error-bg: #f8d7da;
            --error-color: #721c24;
            --error-border: #f5c6cb;
            --debug-bg: #fff3cd;
            --debug-color: #856404;
            --debug-border: #ffeeba;
            --debug-output-bg: #f8f9fa;
            --debug-output-border: #6c757d;
            --image-bg: #f0f0f0;
            --shadow: 0 2px 10px rgba(0,0,0,0.1);
        }

        [data-theme="dark"] {
            --bg-color: #1a1a1a;
            --container-bg: #2d2d2d;
            --text-color: #e0e0e0;
            --text-secondary: #b0b0b0;
            --text-muted: #888;
            --border-color: #404040;
            --border-light: #555;
            --primary-color: #4a9eff;
            --primary-hover: #3d8bdb;
            --danger-color: #ff6b6b;
            --danger-hover: #e55a5a;
            --success-bg: #1e3a2e;
            --success-color: #4caf50;
            --success-border: #2e5233;
            --error-bg: #3d1a1a;
            --error-color: #f44336;
            --error-border: #5a2a2a;
            --debug-bg: #2d2a1a;
            --debug-color: #ffeb3b;
            --debug-border: #3d3520;
            --debug-output-bg: #2a2a2a;
            --debug-output-border: #555;
            --image-bg: #3a3a3a;
            --shadow: 0 2px 10px rgba(0,0,0,0.3);
        }

        * {
            box-sizing: border-box;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            line-height: 1.6;
            color: var(--text-color);
            margin: 0;
            padding: 20px;
            background-color: var(--bg-color);
            transition: background-color 0.3s ease, color 0.3s ease;
        }
        .container {
            max-width: 600px;
            margin: 0 auto;
            background: var(--container-bg);
            padding: 20px;
            border-radius: 10px;
            box-shadow: var(--shadow);
            transition: background-color 0.3s ease, box-shadow 0.3s ease;
            position: relative;
        }
        .theme-toggle {
            position: absolute;
            top: 20px;
            right: 20px;
            background: var(--border-color);
            border: none;
            border-radius: 50%;
            width: 40px;
            height: 40px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 18px;
            transition: background-color 0.3s ease, transform 0.2s ease;
            z-index: 10;
        }
        .theme-toggle:hover {
            background: var(--border-light);
            transform: scale(1.1);
        }
        h1 {
            color: var(--text-color);
            margin-bottom: 30px;
            text-align: center;
            padding-right: 60px;
            transition: color 0.3s ease;
        }
        .form-group {
            margin-bottom: 20px;
        }
        label {
            display: block;
            margin-bottom: 5px;
            font-weight: 600;
            color: var(--text-secondary);
            transition: color 0.3s ease;
        }
        input[type="text"],
        input[type="password"],
        input[type="url"],
        textarea {
            width: 100%;
            padding: 10px;
            border: 1px solid var(--border-color);
            border-radius: 5px;
            font-size: 16px;
            font-family: inherit;
            background-color: var(--container-bg);
            color: var(--text-color);
            transition: border-color 0.3s ease, background-color 0.3s ease, color 0.3s ease;
        }
        input[type="text"]:focus,
        input[type="password"]:focus,
        input[type="url"]:focus,
        textarea:focus {
            outline: none;
            border-color: var(--primary-color);
        }
        textarea {
            resize: vertical;
            min-height: 100px;
        }
        button {
            background-color: var(--primary-color);
            color: white;
            padding: 12px 24px;
            border: none;
            border-radius: 5px;
            font-size: 16px;
            cursor: pointer;
            width: 100%;
            margin-top: 10px;
            transition: background-color 0.3s ease;
        }
        button:hover {
            background-color: var(--primary-hover);
        }
        button:disabled {
            background-color: #95a5a6;
            cursor: not-allowed;
        }
        .alert {
            padding: 12px;
            margin-bottom: 20px;
            border-radius: 5px;
            transition: background-color 0.3s ease, color 0.3s ease, border-color 0.3s ease;
        }
        .alert-success {
            background-color: var(--success-bg);
            color: var(--success-color);
            border: 1px solid var(--success-border);
        }
        .alert-error {
            background-color: var(--error-bg);
            color: var(--error-color);
            border: 1px solid var(--error-border);
        }
        .alert-warning {
            background-color: var(--debug-bg);
            color: var(--debug-color);
            border: 1px solid var(--debug-border);
        }
        .btn-link {
            background: none;
            border: none;
            color: var(--primary-color);
            padding: 0;
            font-size: 14px;
            cursor: pointer;
            width: auto;
            margin-top: 6px;
            display: inline-block;
            text-decoration: underline;
            transition: color 0.3s ease;
        }
        .btn-link:hover {
            background: none;
            color: var(--primary-hover);
        }
        .image-selector {
            margin-top: 20px;
        }
        .image-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
            gap: 15px;
            margin-top: 10px;
        }
        .image-option {
            position: relative;
            cursor: pointer;
            border: 3px solid transparent;
            border-radius: 5px;
            overflow: hidden;
            background-color: var(--image-bg);
            transition: background-color 0.3s ease, border-color 0.3s ease;
        }
        .image-option img {
            width: 100%;
            height: 120px;
            object-fit: cover;
            display: block;
        }
        .image-option.selected {
            border-color: var(--primary-color);
        }
        .image-option:focus-visible {
            outline: 2px solid var(--primary-color);
            outline-offset: 2px;
        }
        .image-option input[type="checkbox"] {
            position: absolute;
            opacity: 0;
        }
        .image-check {
            position: absolute;
            top: 6px;
            right: 6px;
            min-width: 22px;
            height: 22px;
            padding: 0 6px;
            box-sizing: border-box;
            border-radius: 11px;
            background-color: var(--primary-color);
            color: #fff;
            font-size: 13px;
            font-weight: bold;
            line-height: 1;
            display: none;
            align-items: center;
            justify-content: center;
        }
        .image-option.selected .image-check {
            display: flex;
        }
        .image-featured-label {
            position: absolute;
            bottom: 0;
            left: 0;
            right: 0;
            padding: 2px 0;
            background-color: var(--primary-color);
            color: #fff;
            font-size: 11px;
            text-align: center;
            display: none;
        }
        .image-option.featured .image-featured-label {
            display: block;
        }
        .loading {
            display: none;
            text-align: center;
            margin: 20px 0;
        }
        .spinner {
            border: 3px solid var(--border-color);
            border-top: 3px solid var(--primary-color);
            border-radius: 50%;
            width: 40px;
            height: 40px;
            animation: spin 1s linear infinite;
            margin: 0 auto;
        }
        @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
        .bookmarklet-setup {
            margin: 30px 0 20px;
        }
        .bookmarklet-setup summary {
            cursor: pointer;
            font-weight: 600;
        }
        .bookmarklet-setup li {
            margin-bottom: 8px;
        }
        .bookmarklet-link {
            display: inline-block;
            padding: 8px 14px;
            border: 1px solid var(--primary-color);
            border-radius: 5px;
            color: var(--text-color);
            text-decoration: none;
        }
        .help-text {
            font-size: 14px;
            color: var(--text-muted);
            margin-top: 5px;
            transition: color 0.3s ease;
        }
        #logout {
            background-color: var(--danger-color);
            margin-top: 30px;
        }
        #logout:hover {
            background-color: var(--danger-hover);
        }
        .debug-output {
            background-color: var(--debug-output-bg);
            border: 2px dashed var(--debug-output-border);
            border-radius: 5px;
            padding: 20px;
            margin-top: 20px;
            font-family: 'Courier New', monospace;
            white-space: pre-wrap;
            word-break: break-all;
            color: var(--text-color);
            transition: background-color 0.3s ease, border-color 0.3s ease, color 0.3s ease;
        }
        .debug-notice {
            background-color: var(--debug-bg);
            border: 1px solid var(--debug-border);
            color: var(--debug-color);
            padding: 10px;
            border-radius: 5px;
            margin-bottom: 20px;
            text-align: center;
            transition: background-color 0.3s ease, color 0.3s ease, border-color 0.3s ease;
        }
        .modal {
            display: none;
            position: fixed;
            z-index: 1000;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            overflow: auto;
            background-color: rgba(0, 0, 0, 0.7);
            animation: fadeIn 0.3s ease;
        }
        @keyframes fadeIn {
            from { opacity: 0; }
            to { opacity: 1; }
        }
        @keyframes slideDown {
            from {
                opacity: 0;
                transform: translateY(-20px);
            }
            to {
                opacity: 1;
                transform: translateY(0);
            }
        }
        .modal-content {
            background-color: var(--container-bg);
            margin: 2% auto;
            padding: 0;
            border-radius: 10px;
            width: 90%;
            max-width: 800px;
            box-shadow: 0 4px 20px rgba(0,0,0,0.3);
            max-height: 90vh;
            overflow: hidden;
            display: flex;
            flex-direction: column;
        }
        .modal-header {
            padding: 20px;
            border-bottom: 1px solid var(--border-color);
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .modal-header h2 {
            margin: 0;
            color: var(--text-color);
        }
        .modal-close {
            color: var(--text-muted);
            font-size: 28px;
            font-weight: bold;
            cursor: pointer;
            background: none;
            border: none;
            padding: 0;
            width: 30px;
            height: 30px;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: color 0.3s ease;
        }
        .modal-close:hover,
        .modal-close:focus {
            color: var(--text-color);
        }
        .modal-body {
            padding: 20px;
            overflow-y: auto;
            flex: 1;
        }
        .preview-post {
            color: var(--text-color);
        }
        .preview-post h1 {
            font-size: 28px;
            margin-bottom: 10px;
            color: var(--text-color);
        }
        .preview-meta {
            color: var(--text-muted);
            font-size: 14px;
            margin-bottom: 20px;
            padding-bottom: 10px;
            border-bottom: 1px solid var(--border-color);
        }
        .preview-meta a {
            color: var(--primary-color);
            text-decoration: none;
        }
        .preview-meta a:hover {
            text-decoration: underline;
        }
        .preview-image {
            width: 100%;
            max-width: 100%;
            height: auto;
            border-radius: 5px;
            margin: 20px 0;
        }
        .preview-content {
            line-height: 1.8;
            color: var(--text-color);
        }
        .preview-excerpt {
            font-style: italic;
            color: var(--text-secondary);
            padding: 15px;
            background: var(--image-bg);
            border-left: 3px solid var(--primary-color);
            margin: 15px 0;
            border-radius: 3px;
        }
        .youtube-embed {
            position: relative;
            padding-bottom: 56.25%;
            height: 0;
            overflow: hidden;
            margin: 20px 0;
            border-radius: 5px;
        }
        .youtube-embed iframe {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            border: 0;
        }
        .button-group {
            display: flex;
            gap: 10px;
            margin-top: 10px;
        }
        .button-group button {
            flex: 1;
        }
        .button-secondary {
            background-color: var(--text-muted);
        }
        .button-secondary:hover {
            background-color: var(--text-secondary);
        }
        .success-notification {
            position: fixed;
            top: 20px;
            left: 50%;
            transform: translateX(-50%);
            background-color: var(--success-bg);
            color: var(--success-color);
            border: 2px solid var(--success-border);
            padding: 20px 30px;
            border-radius: 10px;
            box-shadow: 0 4px 20px rgba(0,0,0,0.3);
            z-index: 2000;
            min-width: 400px;
            text-align: center;
            animation: slideDown 0.5s ease;
            font-size: 16px;
        }
        .success-notification strong {
            display: block;
            margin-bottom: 10px;
            font-size: 18px;
        }
        .success-notification a {
            color: var(--success-color);
            text-decoration: underline;
            font-weight: 600;
        }
        .success-notification a:hover {
            opacity: 0.8;
        }
    </style>
</head>
<body>
    <div class="container">
        <button class="theme-toggle" id="themeToggle" title="Toggle dark mode">
            <span id="themeIcon">🌙</span>
        </button>
        {% if not authenticated %}
        <h1>Login</h1>
        <form id="loginForm">
            <div class="form-group">
                <label for="token">Access Token</label>
                <input type="password" id="token" name="token" required>
            </div>
            <button type="submit">Login</button>
        </form>
        {% else %}
        <h1>Create New Link Post</h1>
        
        {% if debug_mode %}
        <div class="debug-notice">
            🚧 DEBUG MODE - Posts will not be pushed to GitHub
        </div>
        {% endif %}
        
        <div id="alerts"></div>
        
        <form id="linkForm">
            <div class="form-group">
                <label for="url">URL</label>
                <input type="url" id="url" name="url" required placeholder="https://example.com/article">
                <button type="button" id="fetchMetadata">Fetch Metadata</button>
                <button type="button" id="manualEntryToggle" class="btn-link">Enter manually instead</button>
            </div>
            
            <div class="loading" id="loading">
                <div class="spinner"></div>
                <p>Fetching metadata...</p>
            </div>
            
            <div class="form-group">
                <label for="title">Title</label>
                <input type="text" id="title" name="title" required>
            </div>
            
            <div class="form-group">
                <label for="source">Source (optional)</label>
                <input type="text" id="source" name="source" placeholder="via HackerNews">
                <p class="help-text">Leave empty to auto-generate from domain</p>
            </div>
            
            <div class="form-group">
                <label for="excerpt">Excerpt (optional)</label>
                <textarea id="excerpt" name="excerpt" placeholder="A brief quote or description..."></textarea>
            </div>
            
            <div class="form-group">
                <label for="content">Your Commentary</label>
                <textarea id="content" name="content" placeholder="Your thoughts about this link..."></textarea>
            </div>
            
            <div class="form-group" id="manualImageGroup" style="display: none;">
                <label for="manualImageUrl">Image URL (optional)</label>
                <input type="url" id="manualImageUrl" placeholder="https://example.com/image.jpg">
                <p class="help-text">Paste a direct image URL to use as the featured image</p>
            </div>

            <div class="image-selector" id="imageSelector" style="display: none;">
                <label>Select Images (optional)</label>
                <p class="help-text">Click an image to select it, click it again to deselect. Select more than one to add a gallery &mdash; the first image you pick becomes the featured image and the rest are added to the post body in the order you picked them.</p>
                <button type="button" id="loadMoreImages" style="display: none; margin-bottom: 15px;">Load More Images</button>
                <button type="button" id="clearImageSelection" class="btn-link" style="display: none; margin-bottom: 15px;">Clear selection</button>
                <div class="image-grid" id="imageGrid"></div>
            </div>

            <div class="button-group">
                <button type="button" id="previewButton" class="button-secondary">Preview Post</button>
                <button type="submit" id="submitButton">Create Post</button>
            </div>
        </form>
        
        <details class="bookmarklet-setup">
            <summary>Set up the bookmarklet</summary>
            <p>It opens this form with the page you're on filled in. Select some text first to use it as the excerpt.</p>
            <p><strong>On a computer:</strong> drag this to your bookmarks bar.</p>
            <p><a class="bookmarklet-link" id="bookmarkletLink" href="#">Send to Hugo</a></p>
            <p><strong>On an iPhone, in Safari:</strong></p>
            <ol>
                <li><button type="button" class="btn-link" id="copyBookmarklet">Copy the code</button></li>
                <li>Bookmark any page and name it "Send to Hugo".</li>
                <li>Edit that bookmark and paste the code in as its address.</li>
                <li>On a page you want to post, open your bookmarks and tap it.</li>
            </ol>
            <textarea id="bookmarkletCode" readonly aria-label="Bookmarklet code" style="display: none;"></textarea>
        </details>

        <button id="logout">Logout</button>
        {% endif %}
    </div>

    <!-- Preview Modal -->
    <div id="previewModal" class="modal">
        <div class="modal-content">
            <div class="modal-header">
                <h2>Post Preview</h2>
                <button class="modal-close" id="closeModal">&times;</button>
            </div>
            <div class="modal-body">
                <div id="previewContent" class="preview-post"></div>
            </div>
        </div>
    </div>

    <script>
        // Theme switching functionality
        function initTheme() {
            const savedTheme = localStorage.getItem('theme') || 'dark';
            const themeToggle = document.getElementById('themeToggle');
            const themeIcon = document.getElementById('themeIcon');
            
            // Apply saved theme
            document.documentElement.setAttribute('data-theme', savedTheme);
            updateThemeIcon(savedTheme, themeIcon);
            
            // Theme toggle event listener
            themeToggle.addEventListener('click', () => {
                const currentTheme = document.documentElement.getAttribute('data-theme');
                const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
                
                document.documentElement.setAttribute('data-theme', newTheme);
                localStorage.setItem('theme', newTheme);
                updateThemeIcon(newTheme, themeIcon);
            });
        }
        
        function updateThemeIcon(theme, iconElement) {
            iconElement.textContent = theme === 'dark' ? '☀️' : '🌙';
        }
        
        // Initialize theme on page load
        document.addEventListener('DOMContentLoaded', initTheme);
        
        {% if authenticated %}
        let manualMode = false;

        function toggleManualMode(forceOn) {
            manualMode = forceOn !== undefined ? forceOn : !manualMode;
            const fetchBtn = document.getElementById('fetchMetadata');
            const toggleBtn = document.getElementById('manualEntryToggle');
            const manualImageGroup = document.getElementById('manualImageGroup');
            const imageSelector = document.getElementById('imageSelector');

            if (manualMode) {
                fetchBtn.style.display = 'none';
                toggleBtn.textContent = 'Back to auto-fetch';
                manualImageGroup.style.display = 'block';
                imageSelector.style.display = 'none';
                clearImageSelection();
            } else {
                fetchBtn.style.display = '';
                toggleBtn.textContent = 'Enter manually instead';
                manualImageGroup.style.display = 'none';
            }
        }

        document.getElementById('manualEntryToggle').addEventListener('click', () => toggleManualMode());

        function showAlertWithManualOption(errorMessage) {
            const alertDiv = document.createElement('div');
            alertDiv.className = 'alert alert-error';
            alertDiv.innerHTML = escapeHtml(errorMessage) +
                '<br><button type="button" class="btn-link" onclick="toggleManualMode(true)" style="margin-top: 8px; color: inherit; font-weight: bold;">→ Switch to Manual Entry</button>';
            document.getElementById('alerts').appendChild(alertDiv);
            setTimeout(() => alertDiv.remove(), 10000);
        }
        {% endif %}

        {% if not authenticated %}
        document.getElementById('loginForm').addEventListener('submit', async (e) => {
            e.preventDefault();
            const token = document.getElementById('token').value;
            
            try {
                const response = await fetch('/login', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({token})
                });
                
                if (response.ok) {
                    window.location.reload();
                } else {
                    alert('Invalid token');
                }
            } catch (error) {
                alert('Login failed: ' + error.message);
            }
        });
        {% else %}
        function showAlert(message, type = 'success') {
            const alertDiv = document.createElement('div');
            alertDiv.className = `alert alert-${type}`;
            alertDiv.textContent = message;
            document.getElementById('alerts').appendChild(alertDiv);
            setTimeout(() => alertDiv.remove(), 5000);
        }

        function showSuccessNotification(message, githubUrl = null) {
            const notification = document.createElement('div');
            notification.className = 'success-notification';

            let content = `<strong>✓ ${message}</strong>`;
            if (githubUrl) {
                content += `<a href="${githubUrl}" target="_blank">View file on GitHub →</a>`;
            }
            notification.innerHTML = content;

            document.body.appendChild(notification);

            // Scroll to top to make it visible
            window.scrollTo({ top: 0, behavior: 'smooth' });

            // Remove after 10 seconds
            setTimeout(() => {
                notification.style.opacity = '0';
                setTimeout(() => notification.remove(), 300);
            }, 10000);
        }

        function extractYouTubeId(url) {
            const patterns = [
                /(?:https?:\/\/)?(?:www\.)?youtube\.com\/watch\?v=([a-zA-Z0-9_-]{11})/,
                /(?:https?:\/\/)?(?:www\.)?youtube\.com\/embed\/([a-zA-Z0-9_-]{11})/,
                /(?:https?:\/\/)?youtu\.be\/([a-zA-Z0-9_-]{11})/,
                /(?:https?:\/\/)?(?:www\.)?youtube\.com\/v\/([a-zA-Z0-9_-]{11})/,
                /(?:https?:\/\/)?(?:www\.)?youtube\.com\/shorts\/([a-zA-Z0-9_-]{11})/
            ];

            for (const pattern of patterns) {
                const match = url.match(pattern);
                if (match) return match[1];
            }
            return null;
        }

        function generatePreview() {
            const url = document.getElementById('url').value;
            const title = document.getElementById('title').value;
            const source = document.getElementById('source').value;
            const excerpt = document.getElementById('excerpt').value;
            const content = document.getElementById('content').value;
            const images = collectSelectedImages();

            if (!url || !title) {
                showAlert('Please enter at least a URL and title to preview', 'error');
                return;
            }

            // Generate preview HTML
            let previewHTML = `<h1>${escapeHtml(title)}</h1>`;

            // Add metadata
            const now = new Date();
            const dateStr = now.toLocaleDateString('en-US', {
                year: 'numeric',
                month: 'long',
                day: 'numeric'
            });
            previewHTML += `<div class="preview-meta">`;
            previewHTML += `Posted on ${dateStr} | `;
            previewHTML += `<a href="${escapeHtml(url)}" target="_blank">${escapeHtml(source || new URL(url).hostname.replace(/^www\\./, ''))}</a>`;
            previewHTML += `</div>`;

            // Check if it's a YouTube video
            const youtubeId = extractYouTubeId(url);
            if (youtubeId) {
                previewHTML += `<div class="youtube-embed">`;
                previewHTML += `<iframe src="https://www.youtube.com/embed/${youtubeId}" allowfullscreen></iframe>`;
                previewHTML += `</div>`;
            }

            // Add featured image if selected
            if (images.length > 0) {
                previewHTML += `<img src="${escapeHtml(images[0])}" alt="Featured image" class="preview-image">`;
            }

            // Add excerpt if provided
            if (excerpt) {
                previewHTML += `<div class="preview-excerpt">${escapeHtml(excerpt)}</div>`;
            }

            // Remaining images render from the post body, below the featured image
            images.slice(1).forEach((image, index) => {
                previewHTML += `<img src="${escapeHtml(image)}" alt="Image ${index + 2}" class="preview-image">`;
            });

            // Add content if provided
            if (content) {
                previewHTML += `<div class="preview-content">${escapeHtml(content).replace(/\\n/g, '<br>')}</div>`;
            }

            // Display in modal
            document.getElementById('previewContent').innerHTML = previewHTML;
            document.getElementById('previewModal').style.display = 'block';
        }

        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            // Quotes too, since this is also used inside attributes
            return div.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
        }

        // Preview modal functionality
        document.getElementById('previewButton')?.addEventListener('click', generatePreview);

        document.getElementById('closeModal')?.addEventListener('click', () => {
            document.getElementById('previewModal').style.display = 'none';
        });

        // Close modal when clicking outside
        window.addEventListener('click', (event) => {
            const modal = document.getElementById('previewModal');
            if (event.target === modal) {
                modal.style.display = 'none';
            }
        });

        // Close modal with Escape key
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                document.getElementById('previewModal').style.display = 'none';
            }
        });
        
        document.getElementById('fetchMetadata').addEventListener('click', async () => {
            const url = document.getElementById('url').value;
            if (!url) {
                showAlert('Please enter a URL first', 'error');
                return;
            }
            
            document.getElementById('loading').style.display = 'block';
            
            try {
                const response = await fetch('/fetch-metadata', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({url})
                });
                
                const data = await response.json();
                
                if (data.error) {
                    if (data.error.includes('403')) {
                        showAlertWithManualOption(data.error);
                    } else {
                        showAlert(data.error, 'error');
                    }
                } else {
                    if (data.title) {
                        document.getElementById('title').value = data.title;
                    }
                    if (data.source && !document.getElementById('source').value) {
                        document.getElementById('source').value = data.source;
                    }
                    
                    // Display images if found
                    if (data.images && data.images.length > 0) {
                        displayImages(data.images);
                        showAlert('Metadata fetched successfully!');
                    } else {
                        document.getElementById('loadMoreImages').style.display = 'inline-block';
                        showAlert('Metadata fetched, but no images found. Try "Load More Images" for dynamic content.', 'warning');
                    }
                }
            } catch (error) {
                showAlert('Failed to fetch metadata: ' + error.message, 'error');
            } finally {
                document.getElementById('loading').style.display = 'none';
            }
        });
        
        document.getElementById('loadMoreImages').addEventListener('click', async () => {
            const url = document.getElementById('url').value;
            if (!url) {
                showAlert('Please enter a URL first', 'error');
                return;
            }
            
            document.getElementById('loading').style.display = 'block';
            document.getElementById('loadMoreImages').disabled = true;
            document.getElementById('loadMoreImages').textContent = 'Loading...';
            
            try {
                const response = await fetch('/fetch-metadata-playwright', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({url})
                });
                
                const data = await response.json();
                
                if (data.error) {
                    showAlert(data.error, 'error');
                } else {
                    if (data.images && data.images.length > 0) {
                        displayImages(data.images);
                        showAlert(`Found ${data.images.length} images using deep scraping!`);
                    } else {
                        showAlert('No additional images found even with deep scraping.', 'warning');
                    }
                }
            } catch (error) {
                showAlert('Failed to load more images: ' + error.message, 'error');
            } finally {
                document.getElementById('loading').style.display = 'none';
                document.getElementById('loadMoreImages').disabled = false;
                document.getElementById('loadMoreImages').textContent = 'Load More Images';
            }
        });
        
        // Selected image URLs, in the order the user picked them. The first is
        // the featured image; the rest are appended to the post body.
        let selectedImages = [];

        function renderImageSelection() {
            document.querySelectorAll('.image-option').forEach(el => {
                const input = el.querySelector('input');
                const position = selectedImages.indexOf(input.value);
                const isSelected = position !== -1;

                el.classList.toggle('selected', isSelected);
                el.classList.toggle('featured', position === 0);
                el.setAttribute('aria-pressed', isSelected ? 'true' : 'false');
                input.checked = isSelected;
                el.querySelector('.image-check').textContent = isSelected ? String(position + 1) : '';
            });

            document.getElementById('clearImageSelection').style.display =
                selectedImages.length > 0 ? 'inline-block' : 'none';
        }

        function toggleImageSelection(option) {
            const url = option.querySelector('input').value;
            const position = selectedImages.indexOf(url);

            if (position === -1) {
                selectedImages.push(url);
            } else {
                selectedImages.splice(position, 1);
            }
            renderImageSelection();
        }

        function clearImageSelection() {
            selectedImages = [];
            renderImageSelection();
        }

        // Manual mode still supports a single pasted URL
        function collectSelectedImages() {
            if (manualMode) {
                const manualUrl = document.getElementById('manualImageUrl').value.trim();
                return manualUrl ? [manualUrl] : [];
            }
            return selectedImages.slice();
        }

        function displayImages(images) {
            const imageGrid = document.getElementById('imageGrid');
            imageGrid.innerHTML = '';

            images.forEach((img, index) => {
                const div = document.createElement('div');
                div.className = 'image-option';
                div.tabIndex = 0;
                div.setAttribute('role', 'button');
                div.setAttribute('aria-pressed', 'false');

                // Built via the DOM rather than innerHTML so image URLs containing
                // quotes can't break out of the attribute.
                const input = document.createElement('input');
                input.type = 'checkbox';
                input.name = 'selectedImage';
                input.value = img;
                input.id = `img${index}`;
                input.tabIndex = -1;

                const thumb = document.createElement('img');
                thumb.src = img;
                thumb.alt = `Option ${index + 1}`;
                thumb.loading = 'lazy';

                const check = document.createElement('span');
                check.className = 'image-check';
                check.setAttribute('aria-hidden', 'true');

                const featuredLabel = document.createElement('span');
                featuredLabel.className = 'image-featured-label';
                featuredLabel.textContent = 'Featured';

                div.append(input, thumb, check, featuredLabel);

                div.addEventListener('click', () => toggleImageSelection(div));
                div.addEventListener('keydown', (event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        toggleImageSelection(div);
                    }
                });
                imageGrid.appendChild(div);
            });

            // "Load More Images" re-renders the grid, so drop any selection
            // whose thumbnail is no longer on screen.
            selectedImages = selectedImages.filter(url => images.includes(url));
            renderImageSelection();

            document.getElementById('imageSelector').style.display = 'block';
            document.getElementById('loadMoreImages').style.display = 'inline-block';
        }

        document.getElementById('clearImageSelection').addEventListener('click', clearImageSelection);
        
        document.getElementById('linkForm').addEventListener('submit', async (e) => {
            e.preventDefault();
            
            const submitButton = document.getElementById('submitButton');
            submitButton.disabled = true;
            submitButton.textContent = 'Creating post...';
            
            const formData = {
                url: document.getElementById('url').value,
                title: document.getElementById('title').value,
                source: document.getElementById('source').value,
                excerpt: document.getElementById('excerpt').value,
                content: document.getElementById('content').value,
                images: collectSelectedImages()
            };
            
            try {
                const response = await fetch('/create-post', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(formData)
                });
                
                const data = await response.json();

                if (data.error) {
                    showAlert(data.error, 'error');
                } else {
                    // Show prominent success notification with GitHub link
                    showSuccessNotification('Post created successfully!', data.github_url);

                    // In debug mode, show the generated content
                    if (data.debug_content) {
                        const debugDiv = document.createElement('div');
                        debugDiv.className = 'debug-output';
                        debugDiv.innerHTML = `
                            <h3>Generated Markdown File: ${data.filename}</h3>
                            <pre>${escapeHtml(data.debug_content)}</pre>
                            ${data.image_info ? `<h3>Image would be saved as: ${data.image_info}</h3>` : ''}
                        `;
                        document.querySelector('.container').appendChild(debugDiv);
                    }

                    document.getElementById('linkForm').reset();
                    clearImageSelection();
                    document.getElementById('imageSelector').style.display = 'none';
                    if (manualMode) toggleManualMode(false);
                }
            } catch (error) {
                showAlert('Failed to create post: ' + error.message, 'error');
            } finally {
                submitButton.disabled = false;
                submitButton.textContent = 'Create Post';
            }
        });
        
        // ---------- bookmarklet ----------

        // This function's source is the bookmarklet, so it runs on other
        // people's pages: it can't use anything outside itself. The page goes in
        // the URL fragment, which never reaches a server and isn't blocked by a
        // site's form-action policy the way a form POST can be.
        //
        // og: tags are ignored when og:url is for another page, because sites
        // like YouTube leave the old tags in place as you move around.
        function sendPage(app) {
            const meta = (name) => {
                const el = document.querySelector('meta[property="' + name + '"],meta[name="' + name + '"]');
                return el ? el.content.trim() : '';
            };
            const absolute = (u) => {
                try { return new URL(u, document.baseURI).href; } catch (e) { return ''; }
            };
            const key = (u) => {
                const p = new URL(u);
                return p.pathname.replace(/[/]$/, '') + '|' + p.searchParams.get('v');
            };
            const ogUrl = meta('og:url') && absolute(meta('og:url'));
            const current = !ogUrl || key(ogUrl) === key(location.href);

            const found = current ? [meta('og:image'), meta('twitter:image')] : [];
            const loaded = [];
            const waiting = [];
            document.querySelectorAll('img').forEach((img) => {
                const w = img.naturalWidth, h = img.naturalHeight;
                const lazy = img.dataset.src || img.dataset.lazySrc || img.dataset.original;
                if (w >= 200 && h >= 100) loaded.push([w * h, img.currentSrc || img.src]);
                else if (lazy) waiting.push(lazy);
                else if (!img.complete) waiting.push(img.currentSrc || img.src);
            });
            loaded.sort((a, b) => b[0] - a[0]);
            const images = found.concat(loaded.map((x) => x[1]), waiting)
                .filter(Boolean).map(absolute)
                .filter((u) => /^https?:/.test(u) && !/[.]svg([?#]|$)/i.test(u));

            const target = app + '/#data=' + encodeURIComponent(JSON.stringify({
                url: location.href,
                title: (current && meta('og:title')) || document.title,
                excerpt: String(getSelection()).trim(),
                images: Array.from(new Set(images)).slice(0, 30)
            }));
            const tab = window.open(target, '_blank');
            if (tab) tab.opener = null;
            else location.href = target;
        }

        function bookmarkletHref() {
            const code = '(' + sendPage.toString().replace(/\\s*\\n\\s*/g, '\\n') + ')(' + JSON.stringify(location.origin) + ')';
            return 'javascript:' + encodeURIComponent(code);
        }

        // Fill the form from a page the bookmarklet sent. Signed out, the
        // fragment stays in the address until after login. Anyone can make a
        // link like this, so treat what's in it as untrusted.
        function applySentPage() {
            const prefix = '#data=';
            if (!location.hash.startsWith(prefix)) return;
            const raw = location.hash.slice(prefix.length);
            history.replaceState(null, '', location.pathname);

            const isWebUrl = (u) => typeof u === 'string' && /^https?:/i.test(u) && URL.canParse(u);
            const text = (v) => typeof v === 'string' ? v : '';
            let page = null;
            try { page = JSON.parse(decodeURIComponent(raw)); } catch (error) { /* handled below */ }
            if (!page || !isWebUrl(page.url)) {
                showAlert("Couldn't read the page the bookmarklet sent. Paste its URL instead.", 'error');
                return;
            }

            document.getElementById('url').value = page.url;
            document.getElementById('title').value = text(page.title);
            document.getElementById('source').value = new URL(page.url).hostname.replace('www.', '');
            document.getElementById('excerpt').value = text(page.excerpt);

            const images = (Array.isArray(page.images) ? page.images : []).filter(isWebUrl);
            if (images.length > 0) {
                displayImages(images);
                // This would swap the page's own images for whatever the server can fetch
                document.getElementById('loadMoreImages').style.display = 'none';
            } else {
                toggleManualMode(true);
                showAlert('No images found on that page. You can paste an image URL.', 'warning');
            }
        }

        const bookmarkletLink = document.getElementById('bookmarkletLink');
        bookmarkletLink.href = bookmarkletHref();
        bookmarkletLink.addEventListener('click', (event) => event.preventDefault());

        document.getElementById('copyBookmarklet').addEventListener('click', async (event) => {
            const button = event.currentTarget;
            try {
                await navigator.clipboard.writeText(bookmarkletHref());
                button.textContent = 'Copied';
                setTimeout(() => { button.textContent = 'Copy the code'; }, 2000);
            } catch (error) {
                const box = document.getElementById('bookmarkletCode');
                box.value = bookmarkletHref();
                box.style.display = 'block';
                box.select();
            }
        });

        applySentPage();
        window.addEventListener('hashchange', applySentPage);

        document.getElementById('logout').addEventListener('click', async () => {
            await fetch('/logout', {method: 'POST'});
            window.location.reload();
        });
        {% endif %}
    </script>
</body>
</html>
'''

def slugify(text):
    """Create a slug from text"""
    text = text.lower()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[-\s]+', '_', text)
    return text.strip('_')

def extract_youtube_id(url):
    """Extract YouTube video ID from URL"""
    patterns = [
        r'(?:https?://)?(?:www\.)?youtube\.com/watch\?v=([a-zA-Z0-9_-]{11})',
        r'(?:https?://)?(?:www\.)?youtube\.com/embed/([a-zA-Z0-9_-]{11})',
        r'(?:https?://)?youtu\.be/([a-zA-Z0-9_-]{11})',
        r'(?:https?://)?(?:www\.)?youtube\.com/v/([a-zA-Z0-9_-]{11})',
        r'(?:https?://)?(?:www\.)?youtube\.com/shorts/([a-zA-Z0-9_-]{11})',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None

def is_youtube_url(url):
    """Check if URL is a YouTube video"""
    return extract_youtube_id(url) is not None

def fetch_url_metadata(url):
    """Fetch metadata from URL including Open Graph data"""
    try:
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-Site': 'none',
            'Cache-Control': 'max-age=0',
        }
        s = requests.Session()
        response = s.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # Extract title
        title = None
        og_title = soup.find('meta', property='og:title')
        if og_title and og_title.get('content'):
            title = og_title['content']
        else:
            title_tag = soup.find('title')
            if title_tag:
                title = title_tag.text.strip()
        
        # Extract images
        images = []
        
        # Open Graph image
        og_image = soup.find('meta', property='og:image')
        if og_image and og_image.get('content'):
            img_url = og_image['content']
            if not img_url.startswith('http'):
                img_url = urllib.parse.urljoin(url, img_url)
            images.append(img_url)
        
        # Twitter image
        twitter_image = soup.find('meta', {'name': 'twitter:image'})
        if twitter_image and twitter_image.get('content'):
            img_url = twitter_image['content']
            if not img_url.startswith('http'):
                img_url = urllib.parse.urljoin(url, img_url)
            if img_url not in images:
                images.append(img_url)
        
        # Regular images (limit to first 10)
        for img in soup.find_all('img')[:10]:
            img_url = None
            # Check for lazy-loaded images first (data-src, data-lazy-src, etc.)
            for attr in ['data-src', 'data-lazy-src', 'data-original', 'src']:
                if img.get(attr):
                    img_url = img[attr]
                    break
            
            if img_url:
                if not img_url.startswith('http'):
                    img_url = urllib.parse.urljoin(url, img_url)
                # Skip placeholder images and common non-content images
                skip_keywords = ['logo', 'icon', 'avatar', 'blank.png', 'placeholder']
                if img_url not in images and not any(skip in img_url.lower() for skip in skip_keywords):
                    images.append(img_url)
        
        # Extract source from domain
        domain = urllib.parse.urlparse(url).netloc
        source = domain.replace('www.', '')
        
        return {
            'title': title,
            'images': images[:10],  # Limit to 10 images
            'source': source
        }
    except Exception as e:
        return {'error': str(e)}

def fetch_url_metadata_with_playwright(url):
    """Fetch metadata from URL using Playwright for dynamic content"""
    try:
        with sync_playwright() as p:
            # Launch browser (headless for production)
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            
            # Set a reasonable timeout
            page.set_default_timeout(15000)  # 15 seconds
            
            # Navigate to the page
            page.goto(url, wait_until='networkidle')
            
            # Wait a bit more for any lazy loading
            page.wait_for_timeout(3000)
            
            # Try to scroll down to trigger lazy loading
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1000)
            
            # Extract title
            title = None
            try:
                title_element = page.locator('title').first
                if title_element.count() > 0:
                    title = title_element.text_content()
            except:
                pass
            
            # Try Open Graph title as fallback
            if not title:
                try:
                    og_title = page.locator('meta[property="og:title"]').first
                    if og_title.count() > 0:
                        title = og_title.get_attribute('content')
                except:
                    pass
            
            # Extract images
            images = []
            
            # First, look for CSS background images (many modern sites use these)
            import re
            page_content = page.content()
            bg_image_urls = re.findall(r'background-image:\s*url\(["\']?([^"\']+)["\']?\)', page_content)
            
            for bg_url in bg_image_urls:
                if not bg_url.startswith('http'):
                    bg_url = urllib.parse.urljoin(url, bg_url)
                
                # Skip common non-content images
                skip_keywords = ['logo', 'icon', 'avatar', 'blank.png', 'placeholder', 'loading', 'default']
                should_skip = any(skip in bg_url.lower() for skip in skip_keywords)
                
                if not should_skip and bg_url not in images:
                    images.append(bg_url)
            
            # Then get regular image elements if we don't have enough
            if len(images) < 10:
                img_elements = page.locator('img').all()
                
                for img in img_elements:
                    try:
                        # Try different attributes for image URL
                        img_url = None
                        for attr in ['src', 'data-src', 'data-lazy-src', 'data-original']:
                            url_value = img.get_attribute(attr)
                            if url_value:
                                img_url = url_value
                                break
                        
                        if img_url:
                            # Convert relative URLs to absolute
                            if not img_url.startswith('http'):
                                img_url = urllib.parse.urljoin(url, img_url)
                            
                            # Skip common non-content images
                            skip_keywords = ['logo', 'icon', 'avatar', 'blank.png', 'placeholder', 'loading']
                            should_skip = any(skip in img_url.lower() for skip in skip_keywords)
                            
                            # Also check if image is very small (likely an icon)
                            try:
                                bounding_box = img.bounding_box()
                                if (bounding_box and 
                                    bounding_box['width'] > 0 and bounding_box['height'] > 0 and
                                    (bounding_box['width'] < 50 or bounding_box['height'] < 50)):
                                    should_skip = True
                            except:
                                pass
                            
                            if not should_skip and img_url not in images:
                                images.append(img_url)
                                
                                # Limit to 15 images to avoid too many
                                if len(images) >= 15:
                                    break
                    
                    except Exception as e:
                        continue
            
            # Extract source from domain
            domain = urllib.parse.urlparse(url).netloc
            source = domain.replace('www.', '')
            
            browser.close()
            
            return {
                'title': title,
                'images': images,
                'source': source
            }
            
    except Exception as e:
        return {'error': f'Playwright scraping failed: {str(e)}'}

def image_extension(image_url):
    """Pick an output extension for an image URL, ignoring any query string"""
    path = urllib.parse.urlparse(image_url).path.lower()
    return '.png' if path.endswith('.png') else '.jpg'


def image_filename_for(slug, index, image_url):
    """First image keeps the bare slug; later ones get a -2, -3, ... suffix"""
    suffix = '' if index == 0 else f'-{index + 1}'
    return f"{slug}{suffix}{image_extension(image_url)}"


def yaml_string(text):
    """Quote text for front matter. A JSON string is also a valid YAML string."""
    return json.dumps(text, ensure_ascii=False)


def download_and_process_image(image_url, filename, page_url=None):
    """Download and process image. page_url is sent as the referrer, which some sites check."""
    request_id = int(time.time() * 1000)  # Simple request ID for tracking
    logger.info(f"[{request_id}] Starting image download - URL: {image_url}, Target: {filename}")
    
    start_time = time.time()
    try:
        logger.info(f"[{request_id}] Sending HTTP request (timeout: 10s)")
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'image/webp,image/*,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        if page_url:
            headers['Referer'] = requests.utils.requote_uri(page_url.split('#')[0])
        response = requests.get(image_url, headers=headers, timeout=10)
        response.raise_for_status()
        
        download_time = time.time() - start_time
        content_length = len(response.content)
        logger.info(f"[{request_id}] Image downloaded successfully - Size: {content_length} bytes, Time: {download_time:.2f}s")
        
        logger.info(f"[{request_id}] Processing image with PIL")
        img = Image.open(BytesIO(response.content))
        original_size = f"{img.width}x{img.height}"
        logger.info(f"[{request_id}] Original image size: {original_size}, Mode: {img.mode}")
        
        # Convert RGBA to RGB if necessary
        if img.mode in ('RGBA', 'LA'):
            logger.info(f"[{request_id}] Converting {img.mode} to RGB")
            background = Image.new('RGB', img.size, (255, 255, 255))
            background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
            img = background
        elif img.mode != 'RGB' and not filename.lower().endswith('.png'):
            # JPEG can't store palette images (GIFs, some PNGs and WebPs)
            img = img.convert('RGB')
        
        # Resize if wider than max width
        if img.width > MAX_IMAGE_WIDTH:
            ratio = MAX_IMAGE_WIDTH / img.width
            new_height = int(img.height * ratio)
            logger.info(f"[{request_id}] Resizing image from {img.width}x{img.height} to {MAX_IMAGE_WIDTH}x{new_height}")
            img = img.resize((MAX_IMAGE_WIDTH, new_height), Image.Resampling.LANCZOS)
        
        # Save as JPEG or PNG
        output = BytesIO()
        if filename.lower().endswith('.png'):
            img.save(output, 'PNG', optimize=True)
            format_used = "PNG"
        else:
            img.save(output, 'JPEG', quality=JPEG_QUALITY, optimize=True)
            format_used = f"JPEG (quality={JPEG_QUALITY})"
        
        final_size = len(output.getvalue())
        total_time = time.time() - start_time
        logger.info(f"[{request_id}] Image processing completed - Format: {format_used}, Final size: {final_size} bytes, Total time: {total_time:.2f}s")
        
        return output.getvalue()
    except requests.exceptions.Timeout:
        logger.error(f"[{request_id}] Image download timed out after 10 seconds - URL: {image_url}")
        raise Exception(f"Image download timed out: {image_url}")
    except requests.exceptions.ConnectionError as e:
        logger.error(f"[{request_id}] Network connection failed - URL: {image_url}, Error: {str(e)}")
        raise Exception(f"Network connection failed for image: {str(e)}")
    except requests.exceptions.HTTPError as e:
        logger.error(f"[{request_id}] HTTP error downloading image - URL: {image_url}, Status: {response.status_code if 'response' in locals() else 'unknown'}")
        raise Exception(f"HTTP error downloading image: {str(e)}")
    except Exception as e:
        total_time = time.time() - start_time
        logger.error(f"[{request_id}] Image processing failed after {total_time:.2f}s - URL: {image_url}, Error: {str(e)}")
        raise Exception(f"Failed to process image: {str(e)}")

@app.route('/')
def index():
    authenticated = session.get('authenticated', False) or DEBUG_MODE
    return render_template_string(HTML_TEMPLATE, authenticated=authenticated, debug_mode=DEBUG_MODE)

@app.route('/login', methods=['POST'])
def login():
    if DEBUG_MODE:
        session['authenticated'] = True
        return jsonify({'success': True})
    
    data = request.json
    if data.get('token') == API_TOKEN:
        session.permanent = True
        session['authenticated'] = True
        return jsonify({'success': True})
    return jsonify({'error': 'Invalid token'}), 401

@app.route('/logout', methods=['POST'])
def logout():
    session.pop('authenticated', None)
    return jsonify({'success': True})

@app.route('/fetch-metadata', methods=['POST'])
def fetch_metadata():
    if not DEBUG_MODE and not session.get('authenticated'):
        return jsonify({'error': 'Not authenticated'}), 401
    
    data = request.json
    url = data.get('url')
    
    if not url:
        return jsonify({'error': 'URL is required'}), 400
    
    metadata = fetch_url_metadata(url)
    return jsonify(metadata)

@app.route('/fetch-metadata-playwright', methods=['POST'])
def fetch_metadata_playwright():
    if not DEBUG_MODE and not session.get('authenticated'):
        return jsonify({'error': 'Not authenticated'}), 401
    
    data = request.json
    url = data.get('url')
    
    if not url:
        return jsonify({'error': 'URL is required'}), 400
    
    metadata = fetch_url_metadata_with_playwright(url)
    return jsonify(metadata)

@app.route('/create-post', methods=['POST'])
def create_post():
    if not DEBUG_MODE and not session.get('authenticated'):
        return jsonify({'error': 'Not authenticated'}), 401
    
    if not DEBUG_MODE and not GITHUB_TOKEN:
        return jsonify({'error': 'GitHub token not configured'}), 500
    
    data = request.json

    # Images arrive as a list; older clients sent a single 'image' string
    images = data.get('images') or ([data['image']] if data.get('image') else [])
    if isinstance(images, str):
        images = [images]
    images = [url for url in images if url]

    # Generate request ID for tracking
    request_id = int(time.time() * 1000)
    logger.info(f"[{request_id}] Post creation request - Title: '{data.get('title', 'No title')}', Image count: {len(images)}")

    # Check if this is a YouTube URL
    is_youtube = is_youtube_url(data['url'])
    youtube_id = extract_youtube_id(data['url']) if is_youtube else None
    
    # Generate filename
    slug = slugify(data['title'])
    filename = f"{slug}.md"
    
    # Format date
    date = datetime.now().strftime('%Y-%m-%dT%H:%M:%S%z')
    # Add timezone offset if not present
    if not date.endswith(('-', '+')):
        date += '-0700'  # Pacific time
    
    # Build front matter
    front_matter = f'''---
title: {yaml_string(data['title'])}
date: {date}
externalLink: {yaml_string(data['url'])}
sourceUrl: {yaml_string(data.get('source', ''))}'''
    
    logger.info(f"[{request_id}] Processing post - Title: {data['title']}, Slug: {slug}, Image URLs: {images or 'None'}")

    # (filename, bytes) per image, in selection order. bytes is None in debug mode.
    processed_images = []
    for index, image_url in enumerate(images):
        logger.info(f"[{request_id}] Starting image processing {index + 1}/{len(images)} for URL: {image_url}")
        try:
            image_filename = image_filename_for(slug, index, image_url)
            logger.info(f"[{request_id}] Generated image filename: {image_filename}")

            if not DEBUG_MODE:
                # Download and process image
                logger.info(f"[{request_id}] Downloading and processing image (production mode)")
                image_data = download_and_process_image(image_url, image_filename, data['url'])
                logger.info(f"[{request_id}] Image processing completed successfully")
            else:
                logger.info(f"[{request_id}] Skipping image download (debug mode)")
                image_data = None

            processed_images.append((image_filename, image_data))
        except Exception as e:
            logger.error(f"[{request_id}] Image processing failed - Error: {str(e)}")
            logger.error(f"[{request_id}] Post creation aborted due to image processing failure")
            return jsonify({'error': f'Failed to process image: {str(e)}'}), 500

    # Only the first image is the featured image; the rest go in the post body,
    # which keeps the Hugo templates unchanged.
    if processed_images:
        front_matter += f'\nfeaturedImage: "/images/{processed_images[0][0]}"'
        logger.info(f"[{request_id}] Added featuredImage field to front matter")

    # Add excerpt if provided (independent of image)
    if data.get('excerpt'):
        front_matter += f'\nexcerpt: {yaml_string(data["excerpt"])}'
    
    front_matter += '\n--- '
    
    # Build content
    content = front_matter + '\n'
    
    # Add YouTube embed for YouTube URLs
    if is_youtube and youtube_id:
        logger.info(f"[{request_id}] Adding YouTube embed for video ID: {youtube_id}")
        content += f'\n{{{{< youtube "{youtube_id}" >}}}}\n'

    # Additional images render from the body, below the featured image
    if len(processed_images) > 1:
        alt_text = data['title'].replace('[', '').replace(']', '')
        logger.info(f"[{request_id}] Adding {len(processed_images) - 1} additional image(s) to post body")
        for image_filename, _ in processed_images[1:]:
            content += f'\n![{alt_text}](/images/{image_filename})\n'

    # Add user commentary if provided
    if data.get('content'):
        content += f"\n{data['content']}"

    # In debug mode, just return the generated content
    if DEBUG_MODE:
        logger.info(f"[{request_id}] Debug mode - returning generated content without GitHub upload")
        response = {
            'success': True,
            'filename': filename,
            'debug_content': content
        }
        if processed_images:
            response['image_info'] = ', '.join(
                f"/static/images/{name}" for name, _ in processed_images
            )
        logger.info(f"[{request_id}] Post creation completed successfully (debug mode)")
        return jsonify(response)
    
    try:
        # Connect to GitHub
        logger.info(f"[{request_id}] Connecting to GitHub repository: {GITHUB_REPO}")
        g = Github(GITHUB_TOKEN)
        repo = g.get_repo(GITHUB_REPO)
        branch = repo.default_branch
        branch_ref = repo.get_git_ref(f"heads/{branch}")

        # Create the markdown file
        file_path = f"content/links/{filename}"
        commit_message = f"Add link: {data['title']}"
        
        # Check if file already exists
        try:
            existing_file = repo.get_contents(file_path)
            # If we're here, file exists - append timestamp to make unique
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            filename = f"{slug}_{timestamp}.md"
            file_path = f"content/links/{filename}"
        except:
            # File doesn't exist, which is what we want
            pass
        
        # The markdown and its images go up as one commit. Committing them
        # separately publishes the post before its images exist, so a build
        # triggered in between renders it with broken image links.
        tree_elements = [
            InputGitTreeElement(path=file_path, mode='100644', type='blob', content=content)
        ]

        if not processed_images:
            logger.info(f"[{request_id}] No image to upload")
        for image_filename, image_data in processed_images:
            if not image_data:
                logger.warning(f"[{request_id}] Image filename generated ({image_filename}) but no image data processed - this indicates a bug")
                continue

            image_path = f"static/images/{image_filename}"
            try:
                # Leave an existing image alone; the post still points at it
                existing_image = repo.get_contents(image_path)
                logger.warning(f"[{request_id}] Image already exists in repository: {image_path}")
                continue
            except:
                pass

            # Binary content can't go in a tree element directly, so upload it
            # as a blob first and reference the resulting sha.
            logger.info(f"[{request_id}] Creating blob for image: {image_path}")
            blob = repo.create_git_blob(base64.b64encode(image_data).decode(), 'base64')
            tree_elements.append(
                InputGitTreeElement(path=image_path, mode='100644', type='blob', sha=blob.sha)
            )

        logger.info(f"[{request_id}] Committing {len(tree_elements)} file(s) to {branch} in a single commit")
        base_commit = repo.get_git_commit(branch_ref.object.sha)
        new_tree = repo.create_git_tree(tree_elements, base_commit.tree)
        new_commit = repo.create_git_commit(commit_message, new_tree, [base_commit])
        branch_ref.edit(new_commit.sha)
        logger.info(f"[{request_id}] Commit {new_commit.sha} pushed successfully")

        # Generate GitHub file URL
        github_url = f"https://github.com/{GITHUB_REPO}/blob/{branch}/content/links/{filename}"

        logger.info(f"[{request_id}] Post creation completed successfully - File: {filename}")
        return jsonify({
            'success': True,
            'filename': filename,
            'github_url': github_url
        })
        
    except Exception as e:
        logger.error(f"[{request_id}] Post creation failed - Error: {str(e)}")
        return jsonify({'error': f'Failed to create post: {str(e)}'}), 500

if __name__ == '__main__':
    # Check configuration
    print(f"DEBUG_MODE environment variable: {os.environ.get('DEBUG_MODE')}")
    print(f"DEBUG_MODE evaluated: {DEBUG_MODE}")
    
    if DEBUG_MODE:
        print("🚧 RUNNING IN DEBUG MODE - GitHub integration disabled")
        print("✓ No authentication required")
        print("✓ Posts will be displayed but not pushed to GitHub")
    else:
        print("🚀 RUNNING IN PRODUCTION MODE")
        if not GITHUB_TOKEN:
            print("WARNING: GITHUB_TOKEN not set in environment variables")
        else:
            print("✓ GitHub token configured")
            print(f"✓ Repository: {GITHUB_REPO}")
        if API_TOKEN == 'change-this-token-in-production':
            print("WARNING: Using default API token - please set LINK_POSTER_TOKEN")
    
    app.run(debug=True, host='127.0.0.1', port=5001)