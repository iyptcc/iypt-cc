from django_downloadview import ObjectDownloadView


class InlineDownloadView(ObjectDownloadView):
    attachment = False

    def download_response(self, *args, **kwargs):
        try:
            # Open before streaming so a stale file reference can still return 404.
            self.file_instance.open()
            return super().download_response(*args, **kwargs)
        except FileNotFoundError:
            return self.file_not_found_response()
