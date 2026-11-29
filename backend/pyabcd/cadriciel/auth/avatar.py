import io
import logging
from PIL import Image, ImageDraw, ImageFont
from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from colorsys import hls_to_rgb
import random

logger = logging.getLogger(__name__)

class AvatarView(APIView):
    swagger_schema = None
    """
    Vue pour générer un avatar avec les initiales de l'utilisateur basées sur son email.
    Utilise la même approche que l'endpoint /user fonctionnel.
    """
    
    @method_decorator(cache_page(60 * 60 * 24))  # Cache for 24 hours
    def get(self, request):
        logger.info("🔍 AvatarView: Requête reçue")
        
        try:
            # Récupération des données utilisateur depuis request.user (similaire à UsersViewSet)
            user_email = request.user.get('email')
            
            if not user_email:
                logger.warning("⚠️ Aucun email trouvé dans le token")
                return self.generate_default_avatar_response()
            
            # Extraction des initiales à partir de l'email
            initials = self.get_initials(user_email)
            
            # Génération de l'image avec les initiales
            img_byte_array = self.generate_avatar(initials)
            
            # Retourner l'image comme réponse binaire
            return HttpResponse(
                img_byte_array,
                content_type='image/png'
            )
            
        except Exception as e:
            logger.error(f"❌ Erreur dans AvatarView: {str(e)}", exc_info=True)
            return self.generate_default_avatar_response()
    
    def generate_default_avatar_response(self):
        """Génère un avatar par défaut en cas d'erreur"""
        img_byte_array = self.generate_avatar("??")
        return HttpResponse(
            img_byte_array,
            content_type='image/png'
        )
    
    def get_initials(self, email):
        """Extraire les initiales à partir de l'email"""
        if not email or '@' not in email:
            return "??"
        
        # Récupérer la partie avant le @
        username = email.split('@')[0]
        
        # Vérifier si c'est au format prenom.nom
        if '.' in username:
            parts = username.split('.')
            # Prendre la première lettre de chaque partie
            initials = ''.join([part[0].upper() for part in parts if part])
            # Si plus de 2 parties, prendre seulement les 2 premières
            initials = initials[:2]
        elif ' ' in username:
            # Format "Prénom Nom"
            parts = username.split(' ')
            initials = ''.join([part[0].upper() for part in parts if part])[:2]
        else:
            # Sinon prendre la première lettre du nom d'utilisateur
            initials = username[0].upper()
            
            # Si username est suffisamment long, ajouter une deuxième lettre
            if len(username) > 1:
                initials += username[-1].upper()
        
        # Si nous n'avons pas 2 caractères, compléter
        if len(initials) < 2:
            initials = initials.ljust(2, '?')
        
        return initials[:2]  # Maximum 2 caractères
    
    def generate_avatar(self, initials, size=200, bg_color=None, text_color=(255, 255, 255)):
        if bg_color is None:
            hash_value = sum(ord(c) for c in initials)
            random.seed(hash_value)
            hue = random.randint(0, 360)
            saturation = random.randint(60, 90)
            lightness = random.randint(30, 60)
            r, g, b = hls_to_rgb(hue/360, lightness/100, saturation/100)
            bg_color = (int(r*255), int(g*255), int(b*255))

        image = Image.new('RGBA', (size, size), (255, 255, 255, 0))
        mask = Image.new('L', (size, size), 0)
        draw_mask = ImageDraw.Draw(mask)
        draw_mask.ellipse((0, 0, size, size), fill=255)
        background = Image.new('RGBA', (size, size), bg_color + (255,))
        image = Image.composite(background, image, mask)
        draw = ImageDraw.Draw(image)

        font_size = int(size * 0.4)

        try:
            font = ImageFont.truetype("Arial.ttf", font_size)
        except IOError:
            try:
                font = ImageFont.truetype("DejaVuSans.ttf", font_size)
            except IOError:
                font = ImageFont.load_default()
                font_size = int(size * 0.3)

        try:
            text_bbox = font.getbbox(initials)
            text_width = text_bbox[2] - text_bbox[0]
            text_height = text_bbox[3] - text_bbox[1]
            ascent, descent = font.getmetrics()
            logger.debug(f"Text width: {text_width}, Text height: {text_height}, Ascent: {ascent}, Descent: {descent}")
        except AttributeError:
            text_width, text_height = draw.textsize(initials, font=font)
            ascent, descent = text_height, 0
            logger.debug(f"Fallback - Text width: {text_width}, Text height: {text_height}")

        x = (size - text_width) / 2
        y = y = (size - (ascent + descent)) / 2

        draw.text((x, y), initials, font=font, fill=text_color)

        img_byte_array = io.BytesIO()
        image.save(img_byte_array, format='PNG', quality=95, optimize=True)
        img_byte_array.seek(0)

        return img_byte_array.getvalue()