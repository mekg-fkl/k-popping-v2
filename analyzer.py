import json
import logging
import requests
import re
import os


logger = logging.getLogger(__name__)

class NewsAnalyzer:
    def __init__(self, weights_file='weights.json'):
        # Initial weight configuration
        self.weights_file = os.path.join(os.path.dirname(__file__), weights_file)
        self.weights = self.load_weights()
        self.base_score = 0
        
        # Ensure event_types exists in weights
        if 'event_types' not in self.weights:
            self.weights['event_types'] = {
                "Comeback": ["comeback", "回归", "teaser", "预告"],
                "Award": ["award", "获奖", "win"],
                "Tour": ["tour", "concert", "巡演", "演唱会"],
                "Contract": ["renewal", "续约", "contract"],
                "Debut": ["debut", "出道"]
            }

    def load_weights(self):
        """Loads weights from a JSON file."""
        if os.path.exists(self.weights_file):
            try:
                with open(self.weights_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.warning("Error loading weights file %s: %s. Using default weights.", self.weights_file, e)
        else:
            logger.warning("Weights file not found at %s. Using default weights.", self.weights_file)
        
        # Default fallback weights (minimal set)
        return {
            'keywords': {
                'debut': 10, 'comeback': 10, 'breaking': 7, 'exclusive': 7
            },
            'companies': {
                'hybe': 15, 'sm': 15, 'jyp': 15, 'yg': 15
            },
            'artists': {
                'bts': 20, 'blackpink': 20, 'newjeans': 20, 'aespa': 20
            },
            'penalties': {
                'actor': 10, 'drama': 5
            }
        }

    def generate_douyin_script(self, news_item, article_content):
        """
        Generates a Douyin script using a translation/LLM API.
        Since we don't have a direct LLM key here, we will construct a 
        structured prompt that can be used by the n8n AI Agent, 
        OR we can try to use the free Google Translate trick to at least 
        translate the core content for the user to edit.
        
        For this MVP, we will simply clean and summarize the content 
        into a script-like format using heuristic rules if LLM is not available,
        or prepare the text for n8n.
        """
        if not article_content:
            return "（无法获取正文，请根据标题自由发挥）"
            
        # Simple heuristic summary (First 3 sentences + Last sentence)
        lines = [line.strip() for line in article_content.split('\n') if line.strip()]
        if len(lines) > 5:
            summary_text = "\n".join(lines[:3] + ["..."] + lines[-2:])
        else:
            summary_text = "\n".join(lines)
            
        # We will translate this summary to Chinese to serve as the base script
        # relying on the helper in main.py (passed as dependency? No, let's keep it simple)
        # We will just return the raw Korean/English text here and let main.py handle translation.
        
        return summary_text

    def analyze_news(self, news_item):
        """
        Analyzes a news item and assigns an importance score.
        Returns the news item with added 'score', 'reasons', 'idols', and 'event_types' fields.
        """
        score = self.base_score
        reasons = []
        matched_keywords = set()
        matched_idols = set()
        matched_event_types = set()
        
        # Combine English title/summary with Original title (for Korean keyword matching)
        # Ensure we handle None values safely
        title = news_item.get('title') or ''
        summary = news_item.get('summary') or ''
        original_title = news_item.get('original_title') or ''
        
        text_to_analyze = (title + " " + summary + " " + original_title).lower()
        
        # Helper for matching
        def is_match(keyword, text):
            # Check if keyword contains Korean characters (Hangul Syllables or Jamo)
            # Basic check: if any char > 127
            has_non_ascii = any(ord(c) > 127 for c in keyword)
            
            if has_non_ascii:
                # For Korean, simple inclusion is usually better due to particles
                return keyword in text
            else:
                # For English/ASCII, use word boundaries to avoid partial matches
                # e.g. 'v' matching 'live', 'win' matching 'winter'
                # Escape the keyword to handle special chars like + in 'Disney+'
                # Using lookbehind/lookahead for alphanumeric check is safer than \b for some cases
                pattern = r'(?<![a-zA-Z0-9])' + re.escape(keyword) + r'(?![a-zA-Z0-9])'
                return re.search(pattern, text) is not None
        
        # Check keywords
        for keyword, weight in self.weights['keywords'].items():
            if is_match(keyword, text_to_analyze):
                score += weight
                reasons.append(f"Keyword: {keyword} ({weight})")
                matched_keywords.add(keyword)
        
        # Check companies
        for company, weight in self.weights.get('companies', {}).items():
            if is_match(company, text_to_analyze):
                score += weight
                reasons.append(f"Company: {company} ({weight})")
                matched_keywords.add(company)
        
        # Check artists
        for artist, weight in self.weights['artists'].items():
            if is_match(artist, text_to_analyze):
                score += weight
                reasons.append(f"Artist: {artist} ({weight})")
                matched_keywords.add(artist)
                matched_idols.add(artist)
                
        # Check Event Types
        for event_type, aliases in self.weights.get('event_types', {}).items():
            for alias in aliases:
                if is_match(alias, text_to_analyze):
                    matched_event_types.add(event_type)
                    # Break after finding one match for this event type
                    break
                
        # Check penalties (only apply if we found some positive keywords/artists, 
        # or just apply them to lower the score of pure actor news)
        for penalty_word, weight in self.weights.get('penalties', {}).items():
            if is_match(penalty_word, text_to_analyze):
                score += weight
                reasons.append(f"Penalty: {penalty_word} ({weight})")
                # We don't necessarily need to add penalties to matched_keywords 
                # unless we want to highlight them. Let's add them for transparency.
                matched_keywords.add(penalty_word)
        
        news_item['score'] = score
        news_item['analysis_reasons'] = reasons
        news_item['matched_keywords'] = list(matched_keywords)
        news_item['idols'] = list(matched_idols)
        news_item['event_types'] = list(matched_event_types)
        
        return news_item

    def filter_important_news(self, news_items, threshold=5):
        """
        Filters news items based on a minimum score threshold.
        Returns sorted list of important news.
        """
        analyzed_items = [self.analyze_news(item) for item in news_items]
        
        # Filter
        important_items = [item for item in analyzed_items if item['score'] >= threshold]
        
        # Sort by score descending
        important_items.sort(key=lambda x: x['score'], reverse=True)
        
        return important_items

    def format_for_display(self, news_item):
        """Formats a news item for terminal display."""
        title = news_item.get('title', 'No Title')
        original_title = news_item.get('original_title', '')
        score = news_item.get('score', 0)
        reasons = ", ".join(news_item.get('analysis_reasons', []))
        link = news_item.get('link', '')
        summary = news_item.get('summary', '')
        
        display_str = f"""
--------------------------------------------------
[SCORE: {score}] {title}
--------------------------------------------------
"""
        if original_title:
             display_str += f"Original: {original_title}\n"
             
        display_str += f"""Reasons: {reasons}
Summary: {summary}
Link: {link}
--------------------------------------------------
"""
        return display_str
