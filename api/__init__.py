"""Versioned REST integration API for external systems and future clients.

The API is separate from the server-rendered web pages. It authenticates with
tokens rather than session cookies, and it calls the same ``timesheets.services``
functions as the web pages, so both interfaces enforce identical business rules.
"""
