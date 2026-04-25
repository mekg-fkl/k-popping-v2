from PIL import Image, ImageDraw, ImageFont
import os
import logging
from datetime import datetime

class NewsImageGenerator:
    def __init__(self, template_path="assets/xhs_template.png", font_path="assets/fonts/NotoSansSC-Medium.otf"):
        self.template_path = os.path.join(os.path.dirname(__file__), template_path)
        self.font_path = os.path.join(os.path.dirname(__file__), font_path)
        self.output_dir = os.path.join(os.path.dirname(__file__), "data/output")
        
        if not os.path.exists(self.output_dir):
            os.makedirs(self.output_dir)

    def draw_text_wrapped(self, draw, text, font, max_width, start_x, start_y, line_spacing=10):
        """Draws text wrapped within a maximum width."""
        lines = []
        # Split text by newlines first to respect existing formatting
        paragraphs = text.split('\n')
        
        for paragraph in paragraphs:
            if not paragraph:
                lines.append("")
                continue
                
            current_line = []
            words = list(paragraph) # Treat each character as a word for CJK wrapping
            
            for char in words:
                current_line.append(char)
                # Check width
                test_line = "".join(current_line)
                bbox = draw.textbbox((0, 0), test_line, font=font)
                width = bbox[2] - bbox[0]
                
                if width > max_width:
                    # Remove last char and push to new line
                    current_line.pop()
                    lines.append("".join(current_line))
                    current_line = [char]
            
            if current_line:
                lines.append("".join(current_line))
        
        current_y = start_y
        for line in lines:
            draw.text((start_x, current_y), line, font=font, fill=(0, 0, 0)) # Black text
            bbox = draw.textbbox((0, 0), line, font=font)
            height = bbox[3] - bbox[1]
            current_y += height + line_spacing
            
        return current_y # Return the next Y position

    def generate_summary_card(self, categories):
        """Generates a summary card image from news categories."""
        try:
            if not os.path.exists(self.template_path):
                logging.error(f"Template not found at {self.template_path}")
                # Fallback: Create a blank white image if template missing
                img = Image.new('RGB', (1080, 1920), color=(255, 255, 255))
            else:
                img = Image.open(self.template_path)

            draw = ImageDraw.Draw(img)
            img_width, img_height = img.size
            
            # Layout configuration
            margin_x = 100
            margin_top = 250 # Adjust based on your template header
            margin_bottom = 200 # Adjust based on your template footer
            max_text_width = img_width - (margin_x * 2)
            
            # Fonts
            try:
                title_font = ImageFont.truetype(self.font_path, 40)
                body_font = ImageFont.truetype(self.font_path, 30)
                header_font = ImageFont.truetype(self.font_path, 50)
            except IOError:
                logging.warning("Custom font not found, using default.")
                title_font = ImageFont.load_default()
                body_font = ImageFont.load_default()
                header_font = ImageFont.load_default()

            current_y = margin_top
            
            # 1. Draw Date Header
            today_str = datetime.now().strftime("%Y-%m-%d")
            header_text = f"📅 {today_str} | K-popping 结构化里程碑"
            current_y = self.draw_text_wrapped(draw, header_text, header_font, max_text_width, margin_x, current_y, 20)
            current_y += 40 # Extra spacing after header

            # 2. Draw News Items
            # Combine High and Medium items, take top 5 to fit in image
            all_items = categories['high'] + categories['medium']
            if not all_items:
                all_items = categories['low']
            
            # Limit items to fit
            display_items = all_items[:6] 
            
            for i, item in enumerate(display_items):
                # Check if we are running out of space
                if current_y > img_height - margin_bottom:
                    break
                    
                # Tag / Entities
                idols = item.get('idols', [])
                events = item.get('event_types', [])
                tag_str = ""
                if idols or events:
                    idols_txt = ", ".join(idols) if idols else "群像"
                    events_txt = ", ".join(events) if events else "综合"
                    tag_str = f"[{idols_txt} · {events_txt}] "
                
                # Title
                title = f"🔥 {tag_str}{item['title']}"
                current_y = self.draw_text_wrapped(draw, title, title_font, max_text_width, margin_x, current_y, 10)
                
                # Summary (Optional, might be too long)
                # summary = item.get('summary', '')
                # if summary:
                #    current_y = self.draw_text_wrapped(draw, summary, body_font, max_text_width, margin_x, current_y, 5)
                
                current_y += 40 # Spacing between items

            # Save
            output_filename = f"xhs_news_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            output_path = os.path.join(self.output_dir, output_filename)
            img.save(output_path)
            
            logging.info(f"Image generated at: {output_path}")
            return output_path

        except Exception as e:
            logging.error(f"Image generation failed: {e}", exc_info=True)
            return None
