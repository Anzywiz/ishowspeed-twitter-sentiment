"""Functions used  in scraping twitter searchTimeline endpoint API"""

import requests
import json
from urllib.parse import unquote
import csv
import os
from pathlib import Path
from logger import setup_logger

logger = setup_logger()

cwd = Path(os.getcwd())
data_dir = cwd/'data'

os.makedirs(data_dir, exist_ok=True)

# Load config
config_file = cwd / 'config.json'
with open(config_file, 'r') as f:
    CONFIG = json.load(f)

ROTATING_PROXY = CONFIG['proxy']['url']
proxies = {
    "http": ROTATING_PROXY,
    "https": ROTATING_PROXY,
}


def convert_timestamp(timestamp_str):
    from datetime import datetime
    # Assuming timestamp_str is in the format "Sat Jun 01 23:14:25 +0000 2024"
    dt = datetime.strptime(timestamp_str, "%a %b %d %H:%M:%S +0000 %Y")
    return dt.isoformat()


def save_to_csv(data: list, filename=data_dir / 'tweets.csv'):
    """
    Save tweet data to CSV file
    :param data: list of dictionaries with tweet information
    :param filename: path to CSV file
    :return:
    """
    
    # Handle empty data
    if not data or len(data) == 0:
        logger.warning("No tweets to save. Skipping CSV write.")
        return
    
    # Define the header based on the keys of the first dictionary
    header = data[0].keys()

    try:
        # Check if file exists
        with open(filename, 'r', newline='', encoding='utf-8') as csvfile:
            existing_data = list(csv.reader(csvfile))
            # If file is not empty and header does not match, raise an error
            if existing_data and existing_data[0] != list(header):
                raise ValueError("CSV file header does not match data keys")

    except FileNotFoundError:
        # If the file does not exist, create it
        with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=header)
            writer.writeheader()

    # Append the new data
    with open(filename, 'a', newline='', encoding='utf-8') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=header)
        for row in data:
            writer.writerow(row)
    
    logger.info(f"Saved {len(data)} tweets to file")


def search_timeline_parser(json_data):
    """
    Extract tweet information from `searchTimeline` and return JSON response.
    :param json_data: JSON response from the search timeline.
    :return: List of dictionaries with tweet information.
    """

    data = json_data
    tweet_info_list = []

    instructions = data["data"]["search_by_raw_query"]["search_timeline"]["timeline"]["instructions"]
    for instruction in instructions:
        if instruction["type"] == "TimelineAddEntries":
            entries = instruction["entries"]
            
            for entry in entries:
                if entry["entryId"].startswith("tweet-"):
                    try:
                        tweet_results = entry["content"]["itemContent"]["tweet_results"]["result"]

                        # Check if the tweet data is nested inside "tweet"
                        if "tweet" in tweet_results:
                            tweet_results = tweet_results["tweet"]

                        user_results = tweet_results["core"]["user_results"]["result"]

                        tweet_info = {
                            "tweet_id": str(tweet_results["rest_id"]),
                            "full_text": tweet_results["legacy"]["full_text"],
                            "timestamp": convert_timestamp(tweet_results["legacy"]["created_at"]),
                            "quote_count": tweet_results["legacy"].get("quote_count", 0),
                            "reply_count": tweet_results["legacy"].get("reply_count", 0),
                            "retweet_count": tweet_results["legacy"].get("retweet_count", 0),
                            "likes_count": tweet_results["legacy"].get("favorite_count", 0),
                            "views_count": tweet_results.get('views', {}).get('count', None),
                            "bookmark_count": tweet_results["legacy"].get("bookmark_count", 0),
                            "language": tweet_results["legacy"].get("lang", "unknown"),
                            "is_quote_status": tweet_results["legacy"].get("is_quote_status", False),
                        
                            "user_id": user_results["rest_id"],
                            "username": user_results["core"]["screen_name"],
                            "name": user_results["core"]["name"],
                            "is_blue_verified": user_results.get("is_blue_verified", False),
                            "location": user_results.get("location", {}).get("location", "unknown"),  # FIXED
                            "following_count": user_results["legacy"].get("friends_count", 0),
                            "followers_count": user_results["legacy"].get("followers_count", 0),
                            "statuses_count": user_results["legacy"].get("statuses_count", 0)
                        }

                        tweet_info_list.append(tweet_info)
                    
                    except (KeyError, TypeError) as e:
                        logger.error(f"Error parsing tweet {entry['entryId']}: {e}")
                        continue

    return tweet_info_list


def get_bottom_cursor(data):
    """Parse JSON response for `searchTimeline` end point and get the `cursor value`. Which is used to load the next page."""

    instructions = data.get("data", {}).get("search_by_raw_query", {}).get("search_timeline", {}).get("timeline",
                                                                                                      {}).get(
        "instructions", [])

    # Loop through the instructions to find the cursor with cursorType "Bottom"
    for instruction in instructions:
        if instruction.get("type") == "TimelineAddEntries":
            entries = instruction.get("entries", [])
            for entry in entries:
                content = entry.get("content", {})
                if content.get("entryType") == "TimelineTimelineCursor" and content.get("cursorType") == "Bottom":
                    return content.get("value")
        elif instruction.get("type") == "TimelineReplaceEntry":
            entry = instruction.get("entry", {})
            content = entry.get("content", {})
            if content.get("entryType") == "TimelineTimelineCursor" and content.get("cursorType") == "Bottom":
                return content.get("value")

    # If not found, return None
    return None


def build_query(base_query, start_date=None, end_date=None):
    """
    Build a query with optional date filters
    :param base_query: base search query
    :param start_date: start date in format YYYY-MM-DD or None
    :param end_date: end date in format YYYY-MM-DD or None
    :return: formatted query string
    """
    query = base_query
    
    if end_date:
        query = f"{query} until:{end_date}"
    
    if start_date:
        query = f"{query} since:{start_date}"
    
    return query


def get_search_timeline_response(query, cookie, csrf_token, transaction_id, product="Latest", cursor_value='null'):
    """
    extract tweets from twitter 'SearchTimeline' endpoint and return JSON response
    :param query: search query
    :param cookie: authentication cookie
    :param csrf_token: CSRF token for security
    :param transaction_id: transaction ID for request tracking
    :param product: "Latest" or "Top" (default: "Latest")
    :param cursor_value: pagination cursor value
    :return: JSON response
    """
    
    # Build variables in correct order - cursor must be third
    variables = {
        "rawQuery": query,
        "count": 20,
        "cursor": cursor_value if cursor_value != 'null' else None,
        "querySource": "typed_query",
        "product": product,  # Now configurable
        "withGrokTranslatedBio": False
    }
    
    # Remove cursor if it's null
    if variables["cursor"] is None:
        del variables["cursor"] 

    url = "https://x.com/i/api/graphql/0EwG0qHC-ZDpfS9cfAMI5A/SearchTimeline"

    headers = {
        'Cookie': cookie,
        'X-Csrf-Token': csrf_token,
        'X-Client-Transaction-Id': transaction_id,
        'Content-Type': "application/json",
        'User-Agent': "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
        'authorization': "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA",
        'accept': '*/*',
        'accept-language': 'en-US,en;q=0.9',
        'sec-fetch-site': 'same-origin',
        'sec-fetch-mode': 'cors',
        'sec-fetch-dest': 'empty',
    }

    param = {
        "variables": json.dumps(variables),
        "features": '{"rweb_video_screen_enabled":false,"profile_label_improvements_pcf_label_in_post_enabled":true,"responsive_web_profile_redirect_enabled":false,"rweb_tipjar_consumption_enabled":false,"verified_phone_label_enabled":false,"creator_subscriptions_tweet_preview_api_enabled":true,"responsive_web_graphql_timeline_navigation_enabled":true,"responsive_web_graphql_skip_user_profile_image_extensions_enabled":false,"premium_content_api_read_enabled":false,"communities_web_enable_tweet_community_results_fetch":true,"c9s_tweet_anatomy_moderator_badge_enabled":true,"responsive_web_grok_analyze_button_fetch_trends_enabled":false,"responsive_web_grok_analyze_post_followups_enabled":true,"responsive_web_jetfuel_frame":true,"responsive_web_grok_share_attachment_enabled":true,"responsive_web_grok_annotations_enabled":false,"articles_preview_enabled":true,"responsive_web_edit_tweet_api_enabled":true,"graphql_is_translatable_rweb_tweet_is_translatable_enabled":true,"view_counts_everywhere_api_enabled":true,"longform_notetweets_consumption_enabled":true,"responsive_web_twitter_article_tweet_consumption_enabled":true,"tweet_awards_web_tipping_enabled":false,"responsive_web_grok_show_grok_translated_post":false,"responsive_web_grok_analysis_button_from_backend":true,"post_ctas_fetch_enabled":true,"creator_subscriptions_quote_tweet_preview_enabled":false,"freedom_of_speech_not_reach_fetch_enabled":true,"standardized_nudges_misinfo":true,"tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled":true,"longform_notetweets_rich_text_read_enabled":true,"longform_notetweets_inline_media_enabled":true,"responsive_web_grok_image_annotation_enabled":true,"responsive_web_grok_imagine_annotation_enabled":true,"responsive_web_grok_community_note_auto_translation_is_enabled":false,"responsive_web_enhance_cards_enabled":false}'
    }

    resp = requests.get(url, headers=headers, params=param, timeout=30)
    
    # Only process successful responses
    if resp.status_code != 200:
        logger.error(f"API Error {resp.status_code}: {resp.text[:200]}")
        raise Exception(f"API Error {resp.status_code}: {resp.text[:200]}")
    
    try:
        return resp.json()
    except json.JSONDecodeError as e:
        raise Exception(f"Failed to parse JSON response: {str(e)}")


def read_csv(file_path):
    with open(file_path, mode='r') as file:
        reader = csv.DictReader(file)
        data = list(reader)
    return data


def read_json(file_path):
    with open(file_path, 'r') as file:
        data = json.load(file)
    return data


def cookie_csrf_generator(data):
    """Generator for account credentials"""
    while True:
        for item in data:
            yield item['name'], item['cookies'], item['csrf'], item.get('transaction_id', '')
