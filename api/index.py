"""Vercel serverless entrypoint for EduCore AI (Django WSGI)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from educore.wsgi import application

app = application
