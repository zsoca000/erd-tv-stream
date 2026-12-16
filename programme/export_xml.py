import pandas as pd
import urllib.parse
import xml.etree.ElementTree as ET
from xml.dom import minidom

def create_xml_from_df(df, selected_names, output_xml="final_playlist.xml", fps=25):

    # Érdemes a nevet indexnek tenni a gyorsabb kereséshez
    df = df.set_index('name')

    # 2. XML alapstruktúra
    xmeml = ET.Element("xmeml")
    
    # A Media Express specifikus fejléc (a korábbi fájlod alapján)
    bmd_header = "BMD:22 serialization::archive 18 0 7 101 1920 1080 0 0 14 2 48000 101 1000 25000 22 C:\\Users\\Gep\\Documents 22 C:\\Users\\Gep\\Documents 0 8 1 0 0 2 0 0 0 0  0  0 0 0 0 1 0 0 0 5 0 0 0"
    xmeml.text = f"<![CDATA[{bmd_header}]]>"

    for i, name in enumerate(selected_names):
        if name not in df.index:
            print(f"Figyelem: '{name}' nincs benne a CSV-ben, kihagyom.")
            continue
        
        # Adatok kinyerése a CSV sorból
        video_data = df.loc[name]
        # Ha több azonos nevű fájl van, a loc egy Series-t vagy DataFrame-et ad vissza. 
        # Biztosítsuk, hogy csak az elsőt vesszük:
        if isinstance(video_data, pd.DataFrame):
            video_data = video_data.iloc[0]

        abs_path = video_data['absolute_path']
        duration_sec = video_data['duration_sec']
        
        # Időtartam átszámítása képkockákra
        duration_frames = int(float(duration_sec) * fps)
        
        # Elérési út URL-kódolása (Media Express elvárás)
        clean_path = abs_path.replace("\\", "/")
        path_url = f"file%3A//{urllib.parse.quote(clean_path)}"

        # XML elemek felépítése
        clip = ET.SubElement(xmeml, "clip", id=f"clip_{i}")
        ET.SubElement(clip, "name").text = str(name)
        ET.SubElement(clip, "isGood").text = "FALSE"
        ET.SubElement(clip, "duration").text = str(duration_frames)
        
        rate = ET.SubElement(clip, "rate")
        ET.SubElement(rate, "ntsc").text = "FALSE"
        ET.SubElement(rate, "timebase").text = str(fps)

        file_elem = ET.SubElement(clip, "file", id=str(name))
        ET.SubElement(file_elem, "name").text = str(name)
        ET.SubElement(file_elem, "pathurl").text = path_url
        
        timecode = ET.SubElement(file_elem, "timecode")
        ET.SubElement(timecode, "string").text = "00:00:00:00"
        ET.SubElement(timecode, "displayformat").text = "NDF"
        tc_rate = ET.SubElement(timecode, "rate")
        ET.SubElement(tc_rate, "ntsc").text = "FALSE"
        ET.SubElement(tc_rate, "timebase").text = str(fps)

    # 3. Mentés szép formátumban
    xml_str = ET.tostring(xmeml, encoding='utf-8')
    pretty_xml = minidom.parseString(xml_str).toprettyxml(indent="    ")
    
    # CDATA javítása
    pretty_xml = pretty_xml.replace("&lt;![CDATA[", "<![CDATA[").replace("]]&gt;", "]]>")

    with open(output_xml, "w", encoding="utf-8") as f:
        f.write(pretty_xml)
    
    print(f"\nSiker! A műsorlista elkészült: {output_xml}")
    print(f"Hozzáadott elemek száma: {len(selected_names)}")