from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny

class QueuesMonitorView(APIView):
    swagger_schema = None
    
    permission_classes = [AllowAny]  # Pas besoin d'authentification pour le monitoring
    
    def get(self, request):
        return Response({
            "status": "ok",
            "queues": []  # ou toute autre information que vous voulez renvoyer
        })