from rest_framework.pagination import PageNumberPagination


class OptionalPageNumberPagination(PageNumberPagination):
    """
    Pagination activée uniquement quand le client passe `?page_size=N`.

    Les écrans existants consomment des tableaux bruts : sans `page_size`,
    la réponse reste inchangée. Les nouveaux écrans (listes longues) peuvent
    demander une réponse paginée : { count, next, previous, results }.
    """
    page_size_query_param = 'page_size'
    max_page_size = 500

    def get_page_size(self, request):
        if self.page_size_query_param not in request.query_params:
            return None
        return super().get_page_size(request)
