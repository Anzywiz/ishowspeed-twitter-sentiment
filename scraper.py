from utils import (
    get_bottom_cursor,
    get_search_timeline_response,
    search_timeline_parser,
    save_to_csv,
    read_json,
    cookie_csrf_generator,
    build_query,
    logger
)
from pathlib import Path
from time import sleep
import os
from requests.exceptions import Timeout, ConnectionError

cwd = Path(os.getcwd())
data_dir = cwd / 'data'

# Load config
config_file = cwd / 'config.json'
config_data = read_json(config_file)
accounts = config_data['accounts']
search_config = config_data['search_query']

# Build query
base_query = search_config['base_query']
start_date = search_config.get('start_date')
end_date = search_config.get('end_date')
product = search_config.get('product', 'Latest')

query = build_query(base_query, start_date, end_date)

# Pagination cursor
if os.path.isfile(data_dir / 'bottom_cursor.txt'):
    logger.info("Last page cursor found. Resuming scrape.")
    with open(data_dir / 'bottom_cursor.txt', 'r') as file:
        bottom_cursor = file.read()
else:
    bottom_cursor = 'null'

generator = cookie_csrf_generator(accounts)

def get_next_cookie_csrf():
    return next(generator)

counter = 0

while True:
    try:
        name, cookie, csrf, transaction_id = get_next_cookie_csrf()
        logger.info(f"Current account: {name}")

        response = get_search_timeline_response(
            query=query,
            cookie=cookie,
            csrf_token=csrf,
            transaction_id=transaction_id,
            product=product,
            cursor_value=bottom_cursor
        )

        tweet_data_list = search_timeline_parser(response)

        if tweet_data_list:
            counter += 1
            logger.info(f"({counter}) Extracted tweets: {len(tweet_data_list)}")
            save_to_csv(tweet_data_list)
        else:
            logger.warning("No tweets extracted in this batch")

        bottom_cursor = get_bottom_cursor(response)

        if bottom_cursor is None:
            logger.info("No more pages available. Pagination complete.")
            break

        with open(data_dir / 'bottom_cursor.txt', 'w') as file:
            file.write(bottom_cursor)

        logger.debug("Next page cursor updated")
        sleep(60)

        if counter % 20 == 0:
            logger.warning("Cooldown sleep triggered")
            sleep(60)

    except StopIteration:
        logger.warning("All accounts exhausted. Restarting generator.")
        generator = cookie_csrf_generator(accounts)

    except (Timeout, ConnectionError) as e:
        logger.error(f"Network error at iteration {counter}: {e}")
        sleep(120)

    except Exception as e:
        logger.exception(f"Unhandled error at iteration {counter}: {e}")
        sleep(60)
