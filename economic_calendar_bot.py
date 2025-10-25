import requests
import json
from datetime import datetime
import os
from typing import List, Dict
import logging
import pytz
from bs4 import BeautifulSoup
import re
import gzip

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class EconomicCalendarBot:
    def __init__(self, telegram_token: str, chat_id: str):
        """Initialize the Economic Calendar Bot"""
        self.telegram_token = telegram_token
        self.chat_id = chat_id
        self.base_telegram_url = f"https://api.telegram.org/bot{telegram_token}"
        self.timezone = pytz.timezone('Asia/Kolkata')  # IST timezone
        
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'Cache-Control': 'max-age=0'
        }
        
    def fetch_economic_calendar(self) -> List[Dict]:
        """Fetch economic calendar data for today"""
        try:
            today = datetime.now(self.timezone)
            logger.info(f"Fetching economic calendar for {today.strftime('%A, %B %d, %Y')} (IST)")
            
            # Skip weekends
            if today.weekday() >= 5:
                logger.info("Weekend detected, skipping")
                return []
            
            # Primary source: Investing.com
            events = self.fetch_from_investing(today)
            if events:
                logger.info(f"Successfully fetched {len(events)} events")
                return events
            
            logger.warning("No events found")
            return []
            
        except Exception as e:
            logger.error(f"Error in fetch_economic_calendar: {e}")
            return []
    
    def fetch_from_investing(self, target_date: datetime) -> List[Dict]:
        """Fetch from Investing.com economic calendar API"""
        try:
            date_str = target_date.strftime('%Y-%m-%d')
            logger.info(f"Requesting data for: {date_str}")
            
            session = requests.Session()
            
            # Get cookies from main page
            main_page_url = "https://www.investing.com/economic-calendar/"
            main_response = session.get(main_page_url, headers=self.headers, timeout=15)
            
            if main_response.status_code != 200:
                logger.warning(f"Failed to load main page: {main_response.status_code}")
                return []
            
            # Make API request
            url = "https://www.investing.com/economic-calendar/Service/getCalendarFilteredData"
            
            data = {
                'country[]': '5',  # USA
                'importance[]': '3',  # High importance only
                'timeZone': '55',  # UTC
                'dateFrom': date_str,
                'dateTo': date_str,
                'limit_from': '0'
            }
            
            headers = self.headers.copy()
            headers.update({
                'X-Requested-With': 'XMLHttpRequest',
                'Content-Type': 'application/x-www-form-urlencoded',
                'Referer': 'https://www.investing.com/economic-calendar/',
                'Origin': 'https://www.investing.com'
            })
            
            response = session.post(url, data=data, headers=headers, timeout=15)
            
            if response.status_code == 200:
                raw_content = response.content
                
                # Handle gzip compression
                if raw_content[:2] == b'\x1f\x8b':
                    content = gzip.decompress(raw_content).decode('utf-8')
                else:
                    content = response.text
                
                # Parse JSON response
                try:
                    json_response = json.loads(content)
                    html_content = json_response.get('data', '')
                    
                    if html_content:
                        return self.parse_investing_html(html_content)
                    
                except json.JSONDecodeError:
                    if '<tr' in content:
                        return self.parse_investing_html(content)
                
            return []
            
        except Exception as e:
            logger.error(f"Investing.com error: {e}")
            return []
    
    def parse_investing_html(self, html_content: str) -> List[Dict]:
        """Parse HTML content from Investing.com"""
        try:
            soup = BeautifulSoup(html_content, 'html.parser')
            events = []
            
            event_rows = soup.find_all('tr', {'id': re.compile(r'eventRowId_\d+')})
            
            if not event_rows:
                event_rows = soup.find_all('tr', class_=['js-event-item', 'event'])
            
            for row in event_rows:
                try:
                    # Extract time
                    time_cell = row.find('td', {'class': ['time', 'first', 'left']})
                    time_str = time_cell.text.strip() if time_cell else 'All Day'
                    time_str = self.convert_to_ist(time_str)
                    
                    # Extract event name
                    event_cell = row.find('td', {'class': ['event', 'left event']})
                    if not event_cell:
                        continue
                    
                    event_link = event_cell.find('a')
                    event_name = event_link.text.strip() if event_link else event_cell.text.strip()
                    
                    if not event_name:
                        continue
                    
                    # Extract values
                    actual_cell = row.find('td', {'class': ['act', 'bold']})
                    forecast_cell = row.find('td', {'class': ['fore', 'prev']})
                    previous_cell = row.find('td', {'class': ['prev', 'blackFont']})
                    
                    events.append({
                        'time': time_str,
                        'event': event_name,
                        'actual': self.clean_value(actual_cell.text if actual_cell else None),
                        'forecast': self.clean_value(forecast_cell.text if forecast_cell else None),
                        'previous': self.clean_value(previous_cell.text if previous_cell else None)
                    })
                    
                except Exception as e:
                    continue
            
            logger.info(f"Parsed {len(events)} events")
            return events
            
        except Exception as e:
            logger.error(f"Error parsing HTML: {e}")
            return []
    
    def convert_to_ist(self, time_str: str) -> str:
        """Convert time to IST"""
        try:
            if not time_str or time_str.lower() in ['all day', 'tentative', '']:
                return 'All Day'
            
            time_str = time_str.strip()
            time_formats = ['%H:%M', '%I:%M%p', '%I:%M %p']
            
            parsed_time = None
            for fmt in time_formats:
                try:
                    parsed_time = datetime.strptime(time_str, fmt).time()
                    break
                except:
                    continue
            
            if not parsed_time:
                return time_str
            
            today = datetime.now()
            dt = datetime.combine(today.date(), parsed_time)
            
            eastern = pytz.timezone('America/New_York')
            dt = eastern.localize(dt)
            
            ist_dt = dt.astimezone(self.timezone)
            return ist_dt.strftime('%I:%M %p')
            
        except:
            return time_str
    
    def clean_value(self, value: str) -> str:
        """Clean data values"""
        if not value or value in ['', '-', '--', 'nbsp;', '\xa0', ' ']:
            return None
        
        value = str(value).strip()
        value = value.replace('&nbsp;', '').replace('\xa0', '')
        
        return value if value else None
    
    def format_message(self, events: List[Dict]) -> str:
        """Format calendar events for Telegram"""
        today = datetime.now(self.timezone)
        day_name = today.strftime('%A, %B %d, %Y')
        
        if not events:
            if today.weekday() >= 5:
                return None  # Don't send on weekends
            return f"📊 No high-impact US economic events for {day_name}.\n\n<i>This could be a US holiday or no significant events scheduled.</i>"
        
        message = f"📅 <b>US Economic Calendar - High Impact</b>\n"
        message += f"{day_name} (IST)\n\n"
        message += "🇺🇸 <b>UNITED STATES</b>\n"
        message += "─" * 30 + "\n\n"
        
        # Sort by time
        sorted_events = sorted(events, key=lambda x: '00:00' if x.get('time') == 'All Day' else x.get('time', 'ZZZ'))
        
        for event in sorted_events:
            time = event.get('time', 'All Day')
            event_name = event['event']
            emoji = self.get_emoji(event_name)
            
            message += f"{emoji} <b>{time}</b> - {event_name}\n"
            
            details = []
            if event.get('actual'):
                details.append(f"Actual: <b>{event['actual']}</b>")
            if event.get('forecast'):
                details.append(f"Forecast: {event['forecast']}")
            if event.get('previous'):
                details.append(f"Previous: {event['previous']}")
            
            if details:
                message += f"   {' | '.join(details)}\n"
            message += "\n"
        
        message += "─" * 30 + "\n"
        message += "📈 <i>Stay informed, trade wisely!</i>\n\n"
        message += "<i>Source: Investing.com Economic Calendar</i>"
        
        return message
    
    def get_emoji(self, event_name: str) -> str:
        """Get emoji for event type"""
        event_lower = event_name.lower()
        
        emoji_map = {
            'fed': '🏦', 'fomc': '🏦', 'rate': '🏦',
            'employment': '💼', 'jobs': '💼', 'nfp': '💼', 'payroll': '💼',
            'gdp': '📊',
            'inflation': '💰', 'cpi': '💰', 'ppi': '💰', 'pce': '💰',
            'retail': '🛍️', 'sales': '🛍️',
            'manufacturing': '🏭', 'pmi': '🏭', 'ism': '🏭',
            'housing': '🏠', 'home': '🏠', 'mortgage': '🏠',
            'consumer': '👥', 'confidence': '👥',
            'oil': '🛢️', 'crude': '🛢️', 'petroleum': '🛢️',
            'trade': '🚢', 'import': '🚢', 'export': '🚢'
        }
        
        for keyword, emoji in emoji_map.items():
            if keyword in event_lower:
                return emoji
        
        return '🔴'
    
    def send_telegram(self, message: str) -> bool:
        """Send message to Telegram"""
        if not message:
            logger.info("No message to send")
            return True
        
        try:
            url = f"{self.base_telegram_url}/sendMessage"
            
            payload = {
                'chat_id': self.chat_id,
                'text': message,
                'parse_mode': 'HTML',
                'disable_web_page_preview': True
            }
            
            response = requests.post(url, json=payload, timeout=10)
            response.raise_for_status()
            
            result = response.json()
            if result.get('ok'):
                logger.info("✅ Message sent successfully")
                return True
            else:
                logger.error(f"Telegram error: {result}")
                return False
            
        except Exception as e:
            logger.error(f"Error sending message: {e}")
            return False
    
    def run(self):
        """Main execution"""
        try:
            logger.info("="*60)
            logger.info("Economic Calendar Bot - Daily Run")
            logger.info("="*60)
            
            events = self.fetch_economic_calendar()
            message = self.format_message(events)
            
            if message:
                success = self.send_telegram(message)
                if success:
                    logger.info(f"✅ Completed successfully with {len(events)} events")
                else:
                    logger.error("❌ Failed to send message")
            else:
                logger.info("No message to send (weekend)")
                
        except Exception as e:
            logger.error(f"Error in run: {e}")
            error_msg = f"⚠️ Economic Calendar Bot Error:\n{str(e)}"
            self.send_telegram(error_msg)

def main():
    telegram_token = os.getenv('TELEGRAM_BOT_TOKEN')
    chat_id = os.getenv('TELEGRAM_CHAT_ID')
    
    if not telegram_token or not chat_id:
        logger.error("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return
    
    bot = EconomicCalendarBot(telegram_token, chat_id)
    bot.run()

if __name__ == "__main__":
    main()
