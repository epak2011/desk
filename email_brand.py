"""Email-safe rendering of Trading Desk src/styles.css light-theme tokens.

Hex values are sRGB conversions of the app's OKLCH tokens. Crypto card tints
mirror canonicalTone in src/routes/market.tsx, composited over white.
"""
from html import escape
from html.parser import HTMLParser

FONT = "font-family:'Inter Tight','Segoe UI',system-ui,sans-serif;"
FOREGROUND = '#031A6B'
PRIMARY = '#266EFF'
BORDER = '#D5E0ED'
SURFACE = '#F3F6FA'


def crypto_surface(tone):
    value = str(tone or '').lower()
    if value in ('positive','bullish','constructive'): return '#DCFBDA','#B5D4CA'
    if value in ('negative','bearish'): return '#FFF1EC','#F6C8CC'
    if value in ('warning','caution','cautious','mixed'): return '#FEF8D8','#F1D4A1'
    return SURFACE,BORDER


class InlineBrand(HTMLParser):
    """Inline inherited styles so Gmail/Outlook tables cannot fall back to black."""
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts=[]

    def handle_starttag(self,tag,attrs):
        if tag not in ('body','div','table','tr','td','span','strong','a'):
            self.parts.append(self.get_starttag_text()); return
        attributes=dict(attrs)
        base = FONT
        classes=(attributes.get('class') or '').split()
        if tag=='body': base += f'margin:0;padding:0;background:{SURFACE};color:{FOREGROUND};'
        if 'wrap' in classes: base += f'max-width:600px;margin:0 auto;background:{SURFACE};color:{FOREGROUND};font-size:14px;line-height:1.6;'
        if 'card' in classes: base += f'background:#fff;border:1px solid {BORDER};border-radius:10px;margin:10px 16px;overflow:hidden;'
        if 'card-pad' in classes: base += 'padding:16px 20px;'
        if 'lbl' in classes: base += 'font-size:10px;font-weight:700;letter-spacing:1px;text-transform:uppercase;color:#586A86;margin-bottom:10px;'
        attributes['style']=base+attributes.get('style','')
        self.parts.append('<'+tag+''.join(' '+key+(f'="{escape(value,quote=True)}"' if value is not None else '') for key,value in attributes.items())+'>')

    def handle_startendtag(self,tag,attrs): self.parts.append(self.get_starttag_text())
    def handle_endtag(self,tag): self.parts.append(f'</{tag}>')
    def handle_data(self,data): self.parts.append(data)
    def handle_entityref(self,name): self.parts.append('&'+name+';')
    def handle_charref(self,name): self.parts.append('&#'+name+';')
    def handle_decl(self,decl): self.parts.append('<!'+decl+'>')
    def handle_comment(self,data): self.parts.append('<!--'+data+'-->')


def inline_brand(html):
    parser=InlineBrand(); parser.feed(html); parser.close()
    return ''.join(parser.parts)
