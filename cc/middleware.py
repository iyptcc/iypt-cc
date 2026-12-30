def content_security_policy(get_response):
    def middleware(request):
        response = get_response(request)
        # Grading sheets are embedded PDFs. Keep Django's framing restriction elsewhere.
        ancestors = (
            "'self'" if response.get("X-Frame-Options") == "SAMEORIGIN" else "'none'"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            f"base-uri 'none'; object-src 'self'; frame-src 'self'; frame-ancestors {ancestors}",
        )
        return response

    return middleware
