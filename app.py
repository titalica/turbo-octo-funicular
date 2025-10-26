import streamlit as st
import ezdxf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import matplotlib.pyplot as plt
from io import BytesIO
import re
from typing import List, Dict, Tuple

# Configuration de la page
st.set_page_config(
    page_title="Analyse DWG - Projets Routiers",
    page_icon="🛣️",
    layout="wide"
)

# Titre principal
st.title("🛣️ Analyse et Vérification de Fichiers DWG - Projets Routiers")
st.markdown("---")

# Fonction pour parser la structure
def parse_structure(structure_str: str) -> List[Dict]:
    """
    Parse une structure comme "10AC+20GNF1+20GNB+RS" 
    Retourne une liste de couches avec épaisseur et type
    """
    couches = []
    
    # Split par le signe +
    elements = structure_str.upper().strip().split('+')
    
    for elem in elements:
        elem = elem.strip()
        # Extraire l'épaisseur (chiffres au début) et le type (lettres/chiffres après)
        match = re.match(r'(\d+)([A-Z0-9]+)', elem)
        if match:
            epaisseur = int(match.group(1))
            type_couche = match.group(2)
            couches.append({
                'type': type_couche,
                'epaisseur_cm': epaisseur,
                'epaisseur_m': epaisseur / 100
            })
        elif elem:  # Pour les couches sans épaisseur (comme RS, imprégnation)
            couches.append({
                'type': elem,
                'epaisseur_cm': 0,
                'epaisseur_m': 0
            })
    
    return couches

# Fonction pour calculer la longueur d'une polyligne
def calculate_polyline_length(points: List[Tuple]) -> float:
    """Calcule la longueur totale d'une polyligne"""
    length = 0
    for i in range(len(points) - 1):
        p1 = points[i]
        p2 = points[i + 1]
        # Gérer les tuples avec bulge (x, y, start_width, end_width, bulge)
        if len(p1) >= 2 and len(p2) >= 2:
            dist = np.sqrt((p2[0] - p1[0])**2 + (p2[1] - p1[1])**2)
            # Si il y a un bulge, approximer l'arc
            if len(p1) >= 5 and p1[4] != 0:
                # bulge = tan(angle/4), longueur arc ≈ longueur corde × (1 + bulge²/3)
                bulge = p1[4]
                dist = dist * (1 + abs(bulge)**2 / 3)
            length += dist
    return length

def calculate_polygon_area(points: List[Tuple]) -> float:
    """Calcule l'aire d'un polygone fermé (formule du lacet)"""
    if len(points) < 3:
        return 0
    area = 0
    for i in range(len(points)):
        j = (i + 1) % len(points)
        area += points[i][0] * points[j][1]
        area -= points[j][0] * points[i][1]
    return abs(area) / 2

def get_polyline_width(points: List[Tuple]) -> float:
    """Extrait la largeur moyenne d'une polyligne si elle a des widths"""
    widths = []
    for point in points:
        if len(point) >= 4:  # (x, y, start_width, end_width)
            if point[2] > 0:
                widths.append(point[2])
            if point[3] > 0:
                widths.append(point[3])
    return np.mean(widths) if widths else 0

# Fonction pour détecter le format du fichier
def detect_file_format(file_bytes: bytes) -> str:
    """Détecte si le fichier est DWG ou DXF"""
    # Les fichiers DXF commencent généralement par "0\r\nSECTION" ou similaire
    # Les fichiers DWG ont une signature binaire spécifique
    header = file_bytes[:20]
    
    # Vérifier si c'est un fichier texte (DXF)
    try:
        header_str = header.decode('ascii')
        if 'SECTION' in header_str or header_str.startswith('0\n') or header_str.startswith('0\r\n'):
            return 'DXF'
    except:
        pass
    
    # Vérifier la signature DWG
    if header[:4] == b'AC10' or header[:2] == b'AC':
        return 'DWG'
    
    return 'UNKNOWN'

# Fonction pour extraire les informations d'un fichier DWG/DXF
def extract_dwg_data(uploaded_file) -> Dict:
    """
    Extrait les données géométriques d'un fichier DWG ou DXF
    """
    try:
        # Sauvegarder le fichier temporairement
        file_bytes = uploaded_file.getbuffer()
        file_format = detect_file_format(file_bytes)
        
        # Déterminer l'extension appropriée
        if file_format == 'DXF':
            temp_file = "temp_file.dxf"
        else:
            temp_file = "temp_file.dwg"
        
        with open(temp_file, "wb") as f:
            f.write(file_bytes)
        
        # Tenter de lire le fichier
        try:
            doc = ezdxf.readfile(temp_file)
        except Exception as read_error:
            if file_format == 'DWG':
                return {
                    'success': False,
                    'error': 'dwg_format',
                    'message': f"""Le fichier est au format DWG binaire qui nécessite une conversion.
                    
Pour utiliser votre fichier DWG :

**Option 1 - Convertir en DXF (Recommandé) :**
1. Ouvrez votre fichier dans AutoCAD, BricsCAD, ou DraftSight
2. Menu Fichier → Enregistrer sous
3. Choisissez le format "AutoCAD DXF (*.dxf)"
4. Téléchargez le fichier DXF dans cette application

**Option 2 - Conversion en ligne gratuite :**
1. Utilisez un convertisseur en ligne comme "Zamzar" ou "CloudConvert"
2. Convertissez DWG → DXF
3. Téléchargez le fichier DXF résultant

Le format DXF contient exactement les mêmes informations que le DWG mais dans un format que l'application peut lire directement."""
                }
            else:
                return {
                    'success': False,
                    'error': str(read_error)
                }
        
        modelspace = doc.modelspace()
        
        # Extraction des géométries par layer
        polylines_data = []
        lines_data = []
        texts_data = []
        layers_info = {}
        
        for entity in modelspace:
            layer_name = entity.dxf.layer if hasattr(entity.dxf, 'layer') else 'default'
            
            if layer_name not in layers_info:
                layers_info[layer_name] = {
                    'polylines': 0,
                    'lines': 0,
                    'texts': 0
                }
            
            if entity.dxftype() == 'LWPOLYLINE':
                points = list(entity.get_points())
                length = calculate_polyline_length(points)
                is_closed = entity.is_closed
                area = calculate_polygon_area(points) if is_closed else 0
                width = get_polyline_width(points)
                
                polylines_data.append({
                    'points': points,
                    'length': length,
                    'layer': layer_name,
                    'is_closed': is_closed,
                    'area': area,
                    'width': width
                })
                layers_info[layer_name]['polylines'] += 1
                
            elif entity.dxftype() == 'POLYLINE':
                points = [(v.dxf.location.x, v.dxf.location.y) for v in entity.vertices]
                length = calculate_polyline_length(points)
                is_closed = entity.is_closed
                area = calculate_polygon_area(points) if is_closed else 0
                
                polylines_data.append({
                    'points': points,
                    'length': length,
                    'layer': layer_name,
                    'is_closed': is_closed,
                    'area': area,
                    'width': 0
                })
                layers_info[layer_name]['polylines'] += 1
                
            elif entity.dxftype() == 'LINE':
                start = (entity.dxf.start.x, entity.dxf.start.y)
                end = (entity.dxf.end.x, entity.dxf.end.y)
                length = np.sqrt((end[0] - start[0])**2 + (end[1] - start[1])**2)
                lines_data.append({
                    'start': start,
                    'end': end,
                    'length': length,
                    'layer': layer_name
                })
                layers_info[layer_name]['lines'] += 1
                
            elif entity.dxftype() == 'TEXT' or entity.dxftype() == 'MTEXT':
                text_content = entity.dxf.text if hasattr(entity.dxf, 'text') else ""
                texts_data.append({
                    'text': text_content,
                    'layer': layer_name
                })
                layers_info[layer_name]['texts'] += 1
        
        # Trier les polylignes par longueur (la plus longue est probablement l'axe principal)
        polylines_data.sort(key=lambda x: x['length'], reverse=True)
        
        return {
            'success': True,
            'polylines': polylines_data,
            'lines': lines_data,
            'texts': texts_data,
            'layers': layers_info,
            'nb_entities': len(polylines_data) + len(lines_data) + len(texts_data)
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }

# Fonction pour analyser le fichier DWG
def analyze_dwg(uploaded_file, structure: List[Dict], largeur: float, accotement: float) -> Dict:
    """
    Analyse le fichier DWG et extrait les quantités basées sur la géométrie réelle
    """
    try:
        # Extraire les données du DWG
        dwg_data = extract_dwg_data(uploaded_file)
        
        if not dwg_data['success']:
            return dwg_data
        
        # Séparer les polylignes ouvertes (axes) et fermées (sections/polygones)
        axes = [p for p in dwg_data['polylines'] if not p['is_closed'] and p['length'] > 10]
        polygones = [p for p in dwg_data['polylines'] if p['is_closed'] and p['area'] > 0]
        
        # Calcul de la longueur de l'axe principal
        longueur_axe = 0
        axe_principal = None
        
        if axes:
            # Trier par longueur
            axes.sort(key=lambda x: x['length'], reverse=True)
            
            # Identifier les layers d'axes potentiels (AXE, CENTERLINE, AXIS, etc.)
            axe_layers = set()
            for axe in axes:
                layer_upper = axe['layer'].upper()
                if any(keyword in layer_upper for keyword in ['AXE', 'AXIS', 'CENTER', 'CENTRE', 'ROUTE', 'ROAD']):
                    axe_layers.add(axe['layer'])
            
            # Si des layers d'axe sont identifiés, sommer toutes leurs longueurs
            if axe_layers:
                longueur_axe = sum([a['length'] for a in axes if a['layer'] in axe_layers])
                axe_principal = axes[0]  # Le plus long pour la détection de largeur
            else:
                # Sinon, chercher des axes alignés qui pourraient être des segments d'un même axe
                # Pour simplifier, sommer les 3 plus longues polylignes s'elles existent
                top_axes = axes[:min(3, len(axes))]
                # Vérifier si elles sont potentiellement connectées (longueurs similaires ou alignement)
                if len(top_axes) > 1 and top_axes[0]['length'] / top_axes[1]['length'] < 3:
                    # Probablement des segments du même axe
                    longueur_axe = sum([a['length'] for a in top_axes])
                    axe_principal = top_axes[0]
                else:
                    # Juste le plus long
                    axe_principal = axes[0]
                    longueur_axe = axe_principal['length']
        elif dwg_data['polylines']:
            # Si pas d'axes ouverts, utiliser la plus longue polyligne
            longueur_axe = dwg_data['polylines'][0]['length']
            
        # Si pas de polylignes significatives, chercher dans les lignes
        if longueur_axe < 10 and dwg_data['lines']:
            # Sommer toutes les lignes qui pourraient former l'axe
            total_lines_length = sum([line['length'] for line in dwg_data['lines']])
            longueur_axe = total_lines_length
        
        # Vérifier si on a trouvé une longueur raisonnable
        if longueur_axe < 1:
            return {
                'success': False,
                'error': "Impossible de déterminer la longueur de l'axe routier dans le fichier DWG. Vérifiez que le fichier contient des polylignes ou lignes représentant l'axe de la route."
            }
        
        # Recherche d'informations sur les largeurs dans les textes et polylignes
        largeur_detectee = None
        
        # 1. Chercher dans les widths des polylignes
        if axe_principal and axe_principal.get('width', 0) > 0:
            largeur_detectee = axe_principal['width']
        
        # 2. Chercher dans les textes
        if not largeur_detectee:
            for text_item in dwg_data['texts']:
                text = text_item['text'].upper()
                # Chercher des motifs comme "L=4.00" ou "LARGEUR 4M"
                match = re.search(r'(?:L|LARGEUR|WIDTH)\s*[=:]\s*(\d+\.?\d*)', text)
                if match:
                    largeur_detectee = float(match.group(1))
                    break
        
        # 3. Estimer à partir de polygones fermés (sections transversales)
        if not largeur_detectee and polygones:
            # Chercher des polygones qui pourraient être des sections transversales
            sections_transv = [p for p in polygones if 10 < p['area'] < 1000]
            if sections_transv:
                # Estimer la largeur moyenne à partir de l'aire des sections
                # Si c'est une section de ~5m de long et 4m de large, aire ~20m²
                aire_moyenne = np.mean([p['area'] for p in sections_transv])
                # Estimation approximative: largeur ≈ sqrt(aire) pour une section carrée
                largeur_estimee = np.sqrt(aire_moyenne)
                if 2 < largeur_estimee < 20:
                    largeur_detectee = round(largeur_estimee, 1)
        
        # Vérification de conformité
        conformite_largeur = True
        conformite_message = []
        
        if largeur_detectee and abs(largeur_detectee - largeur) > 0.1:
            conformite_largeur = False
            conformite_message.append(f"⚠️ Largeur détectée ({largeur_detectee}m) différente de la largeur saisie ({largeur}m)")
        
        # Recherche de couches dans les layers du DWG et association avec polygones
        couches_detectees = []
        layer_polygons = {}
        
        for layer_name in dwg_data['layers'].keys():
            layer_upper = layer_name.upper()
            # Récupérer les polygones de ce layer
            layer_polys = [p for p in polygones if p['layer'] == layer_name]
            if layer_polys:
                layer_polygons[layer_name] = layer_polys
            
            for couche in structure:
                if couche['type'] in layer_upper and couche['type'] not in couches_detectees:
                    couches_detectees.append(couche['type'])
        
        # Déterminer la largeur à utiliser pour les calculs
        largeur_calcul = largeur_detectee if largeur_detectee else largeur
        source_largeur = "DWG" if largeur_detectee else "Saisie"
        
        # Calcul de la largeur totale (chaussée + accotements)
        largeur_totale = largeur_calcul + (2 * accotement)
        
        # Calculer les quantités pour chaque couche
        resultats = []
        for couche in structure:
            # Chercher si cette couche a des polygones associés dans le DWG
            surface_dwg = None
            for layer_name, polys in layer_polygons.items():
                if couche['type'] in layer_name.upper():
                    # Utiliser l'aire totale des polygones de ce layer
                    total_area = sum([p['area'] for p in polys])
                    if total_area > 0:
                        surface_dwg = total_area
                        break
            
            # Calculer la surface
            if surface_dwg:
                # Utiliser la surface extraite du DWG
                surface_totale = surface_dwg
                source_surface = "DWG"
            else:
                # Calculer à partir de la longueur et largeur
                surface_chaussee = longueur_axe * largeur_calcul
                
                # Pour les couches de surface (RS, imprégnation), inclure les accotements
                if couche['type'] in ['RS', 'IMPREGNATION', 'IMPRE', 'BB', 'ENROBE']:
                    surface_totale = longueur_axe * largeur_totale
                else:
                    surface_totale = surface_chaussee
                
                source_surface = source_largeur
            
            # Calcul du volume
            if couche['epaisseur_m'] > 0:
                volume = surface_totale * couche['epaisseur_m']
            else:
                volume = 0
            
            # Détection de la couche dans le DWG
            detectee = "✓ DWG" if surface_dwg else (f"✓ {source_surface}" if source_surface == "DWG" else "Calcul")
            
            resultats.append({
                'Couche': couche['type'],
                'Épaisseur (cm)': couche['epaisseur_cm'],
                'Épaisseur (m)': couche['epaisseur_m'],
                'Surface (m²)': round(surface_totale, 2),
                'Volume (m³)': round(volume, 2) if volume > 0 else 'N/A',
                'Source': detectee
            })
        
        # Vérification de conformité des couches
        if couches_detectees:
            couches_manquantes = [c['type'] for c in structure if c['type'] not in couches_detectees]
            if couches_manquantes:
                conformite_message.append(f"⚠️ Couches non trouvées dans le DWG: {', '.join(couches_manquantes)}")
        
        return {
            'success': True,
            'longueur_m': round(longueur_axe, 2),
            'largeur_m': largeur,
            'largeur_detectee': largeur_detectee,
            'largeur_calcul': largeur_calcul,
            'source_largeur': source_largeur,
            'accotement_m': accotement,
            'largeur_totale_m': largeur_totale,
            'surface_totale_m2': round(longueur_axe * largeur_totale, 2),
            'nb_polygones': len(polygones),
            'nb_axes': len(axes),
            'resultats': resultats,
            'nb_polylines': len(dwg_data['polylines']),
            'nb_lines': len(dwg_data['lines']),
            'nb_texts': len(dwg_data['texts']),
            'layers': dwg_data['layers'],
            'couches_detectees': couches_detectees,
            'conformite': len(conformite_message) == 0,
            'conformite_messages': conformite_message
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }

# Fonction pour visualiser le profil en travers
def visualize_profile(structure: List[Dict], largeur: float, accotement: float):
    """
    Crée une visualisation du profil en travers de la route
    """
    fig, ax = plt.subplots(figsize=(12, 6))
    
    # Position x de départ
    x_start = 0
    y_base = 0
    
    # Couleurs pour les différentes couches
    colors = ['#8B4513', '#D2691E', '#CD853F', '#DEB887', '#F4A460', '#FFE4B5']
    
    # Dessiner la chaussée (4m)
    y_current = y_base
    for i, couche in enumerate(structure):
        if couche['epaisseur_m'] > 0:
            color = colors[i % len(colors)]
            ax.fill_between([x_start, x_start + largeur], 
                           y_current, 
                           y_current + couche['epaisseur_m'],
                           color=color, 
                           alpha=0.7,
                           edgecolor='black',
                           linewidth=1.5,
                           label=f"{couche['type']} ({couche['epaisseur_cm']}cm)")
            y_current += couche['epaisseur_m']
    
    # Dessiner les accotements
    if accotement > 0:
        # Accotement gauche
        ax.fill_between([x_start - accotement, x_start], 
                       y_base, 
                       y_base + 0.2,
                       color='gray', 
                       alpha=0.5,
                       edgecolor='black',
                       linewidth=1,
                       label=f"Accotement ({accotement}m)")
        
        # Accotement droit
        ax.fill_between([x_start + largeur, x_start + largeur + accotement], 
                       y_base, 
                       y_base + 0.2,
                       color='gray', 
                       alpha=0.5,
                       edgecolor='black',
                       linewidth=1)
    
    # Configuration du graphique
    ax.set_xlabel('Largeur (m)', fontsize=12, fontweight='bold')
    ax.set_ylabel('Hauteur (m)', fontsize=12, fontweight='bold')
    ax.set_title('Profil en Travers de la Chaussée', fontsize=14, fontweight='bold')
    ax.legend(loc='upper right', fontsize=10)
    ax.grid(True, alpha=0.3)
    ax.set_aspect('equal')
    
    # Limites du graphique
    ax.set_xlim(x_start - accotement - 0.5, x_start + largeur + accotement + 0.5)
    
    return fig

# Interface principale
col1, col2 = st.columns([1, 1])

with col1:
    st.header("📋 Paramètres du Projet")
    
    # Upload du fichier DWG
    uploaded_file = st.file_uploader(
        "Télécharger le fichier DWG/DXF",
        type=['dwg', 'dxf'],
        help="Format DXF recommandé pour une meilleure compatibilité. Les fichiers DWG nécessitent une conversion préalable en DXF."
    )
    
    if uploaded_file:
        file_size = len(uploaded_file.getvalue()) / (1024 * 1024)  # en MB
        st.caption(f"📁 Fichier chargé: {uploaded_file.name} ({file_size:.2f} MB)")
    
    # Paramètres géométriques
    st.subheader("Dimensions de la Chaussée")
    largeur = st.number_input(
        "Largeur de la chaussée (m)",
        min_value=2.0,
        max_value=20.0,
        value=4.0,
        step=0.5
    )
    
    accotement = st.number_input(
        "Largeur de l'accotement (m)",
        min_value=0.0,
        max_value=5.0,
        value=1.0,
        step=0.25
    )
    
    # Pentes
    st.subheader("Pentes")
    col_p1, col_p2 = st.columns(2)
    with col_p1:
        pente_remblai = st.text_input("Pente zone remblai", value="3/2")
    with col_p2:
        pente_deblai = st.text_input("Pente zone déblai", value="2/3")

with col2:
    st.header("🏗️ Structure de la Chaussée")
    
    # Saisie de la structure
    structure_input = st.text_input(
        "Structure proposée",
        value="10AC+20GNF1+20GNB+RS",
        help="Format: épaisseur(cm) + type de matériau, séparés par +. Ex: 10AC+20GNF1+20GNB+RS"
    )
    
    # Parser la structure
    if structure_input:
        try:
            structure = parse_structure(structure_input)
            
            st.subheader("Couches identifiées:")
            for i, couche in enumerate(structure, 1):
                if couche['epaisseur_cm'] > 0:
                    st.write(f"**{i}.** {couche['type']} - {couche['epaisseur_cm']} cm ({couche['epaisseur_m']} m)")
                else:
                    st.write(f"**{i}.** {couche['type']} - Couche de surface")
            
            # Épaisseur totale
            epaisseur_totale = sum([c['epaisseur_cm'] for c in structure])
            st.metric("Épaisseur totale", f"{epaisseur_totale} cm")
            
        except Exception as e:
            st.error(f"Erreur lors de l'analyse de la structure: {str(e)}")
            structure = []
    else:
        structure = []

st.markdown("---")

# Bouton d'analyse
if st.button("🔍 Analyser le fichier DWG", type="primary", use_container_width=True):
    if uploaded_file is None:
        st.error("⚠️ Veuillez télécharger un fichier DWG")
    elif not structure:
        st.error("⚠️ Veuillez saisir une structure valide")
    else:
        with st.spinner("Analyse du fichier DWG en cours..."):
            results = analyze_dwg(uploaded_file, structure, largeur, accotement)
        
        if results['success']:
            st.success("✅ Analyse terminée avec succès!")
            
            # Affichage des informations générales
            st.header("📊 Résultats de l'Analyse")
            
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("Longueur du projet", f"{results['longueur_m']} m")
            with col2:
                st.metric("Largeur chaussée", f"{results['largeur_m']} m")
            with col3:
                st.metric("Largeur totale", f"{results['largeur_totale_m']} m")
            with col4:
                st.metric("Surface totale", f"{results['surface_totale_m2']} m²")
            
            # Tableau des quantités
            st.subheader("📋 Quantités par Couche")
            df = pd.DataFrame(results['resultats'])
            
            # Styling du dataframe
            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True
            )
            
            # Calcul des totaux
            volume_total = sum([r['Volume (m³)'] for r in results['resultats'] if isinstance(r['Volume (m³)'], (int, float))])
            
            col1, col2 = st.columns(2)
            with col1:
                st.metric("Volume total des couches", f"{volume_total:.2f} m³")
            with col2:
                # Détection du fichier
                st.info(f"📁 Éléments détectés: {results['nb_polylines']} polylignes, {results['nb_lines']} lignes, {results['nb_texts']} textes")
            
            # Visualisation du profil en travers
            st.subheader("📐 Profil en Travers de la Chaussée")
            fig = visualize_profile(structure, largeur, accotement)
            st.pyplot(fig)
            
            # Graphique des volumes par couche
            st.subheader("📊 Répartition des Volumes")
            
            # Filtrer les couches avec volume
            couches_avec_volume = [r for r in results['resultats'] if isinstance(r['Volume (m³)'], (int, float)) and r['Volume (m³)'] > 0]
            
            if couches_avec_volume:
                fig_volumes = go.Figure(data=[
                    go.Bar(
                        x=[r['Couche'] for r in couches_avec_volume],
                        y=[r['Volume (m³)'] for r in couches_avec_volume],
                        text=[f"{r['Volume (m³)']:.2f} m³" for r in couches_avec_volume],
                        textposition='auto',
                        marker_color=['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#8c564b']
                    )
                ])
                
                fig_volumes.update_layout(
                    title="Volume de matériaux par couche",
                    xaxis_title="Type de couche",
                    yaxis_title="Volume (m³)",
                    height=400
                )
                
                st.plotly_chart(fig_volumes, use_container_width=True)
            
            # Vérification de conformité
            st.subheader("✅ Vérification de Conformité")
            
            if results['conformite']:
                st.success("✅ Le fichier DWG est conforme à la structure proposée")
            else:
                st.warning("⚠️ Des différences ont été détectées")
            
            # Afficher les messages de conformité
            if results['conformite_messages']:
                for msg in results['conformite_messages']:
                    st.warning(msg)
            else:
                st.info(f"✓ Largeur de chaussée: {largeur} m")
                if results.get('largeur_detectee'):
                    st.info(f"✓ Largeur détectée dans le DWG: {results['largeur_detectee']} m")
                st.info(f"✓ Accotements: {accotement} m de chaque côté")
            
            # Informations sur les layers détectés
            if results.get('layers'):
                with st.expander("📁 Détails des Layers DWG"):
                    layers_df = pd.DataFrame([
                        {
                            'Layer': name,
                            'Polylignes': info['polylines'],
                            'Lignes': info['lines'],
                            'Textes': info['texts']
                        }
                        for name, info in results['layers'].items()
                    ])
                    st.dataframe(layers_df, use_container_width=True, hide_index=True)
            
            # Couches détectées
            if results.get('couches_detectees'):
                st.success(f"✓ Couches détectées dans le DWG: {', '.join(results['couches_detectees'])}")
            else:
                st.info("ℹ️ Aucune couche spécifique détectée dans les noms de layers (calcul basé sur les paramètres saisis)")
            
        else:
            # Vérifier si c'est une erreur de format DWG
            if results.get('error') == 'dwg_format':
                st.error("❌ Format de fichier DWG binaire détecté")
                st.markdown(results.get('message', ''))
            else:
                st.error(f"❌ Erreur lors de l'analyse: {results.get('error', 'Erreur inconnue')}")
                st.info("💡 Conseil: Vérifiez que le fichier DWG/DXF est valide et contient des éléments géométriques (lignes, polylignes)")

# Pied de page
st.markdown("---")
st.markdown(
    """
    <div style='text-align: center; color: #666;'>
    <p>🛣️ Outil d'analyse DWG pour projets routiers - Métrés et avant-métrés</p>
    </div>
    """,
    unsafe_allow_html=True
)
