from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny

class QueuesMonitorView(APIView):
    permission_classes = [AllowAny]  # Pas besoin d'authentification pour le monitoring
    
    def get(self, request):
        return Response({
            "status": "ok",
            "queues": []  
        })