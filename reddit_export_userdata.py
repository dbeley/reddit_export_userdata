"""
reddit_export_userdata: Export userdata of one or several reddit accounts.
"""

import logging
import time
import argparse
import praw
import collections
import csv
from pathlib import Path
from yaml import load, Loader

logger = logging.getLogger()
start_time = time.time()


def read_config(config_file):
    try:
        with open(config_file, "r") as f:
            config = load(f, Loader=Loader)
    except Exception as e:
        logger.error(e)
        return None
    return config


def validate_config(config, args):
    if config is None:
        return False, "Config file could not be read."
    if "users" not in config or not isinstance(config["users"], list):
        return False, "Config must contain a 'users' list."
    for user in config["users"]:
        if not all(
            k in user
            for k in ("username", "password", "client_id", "client_secret", "exports")
        ):
            return (
                False,
                f"User '{user.get('username', 'unknown')}' is missing required fields.",
            )
        if not isinstance(user["exports"], list) or len(user["exports"]) == 0:
            return (
                False,
                f"User '{user.get('username', 'unknown')}' must have at least one export type.",
            )
        valid_exports = {"comments", "submissions", "saved", "upvoted"}
        for export in user["exports"]:
            if export not in valid_exports:
                return (
                    False,
                    f"Unknown export type '{export}' for user '{user.get('username', 'unknown')}'.",
                )
    if "options" in config:
        if not isinstance(config["options"], dict):
            return False, "'options' must be a dictionary."
    return True, "Config is valid."


def reddit_connect(user):
    try:
        reddit = praw.Reddit(
            client_id=user["client_id"],
            client_secret=user["client_secret"],
            user_agent="reddit_export_userdata.py script",
            username=user["username"],
            password=user["password"],
        )
        return reddit
    except Exception as e:
        logger.error(f"Couldn't extract data for user {user['username']}: {e}.")


def create_dict(data, action):
    content = []
    for x in data:
        if not isinstance(x, praw.models.Comment):
            content.append(
                {
                    "title": x.title,
                    "text": x.selftext,
                    "author": str(x.author),
                    "score": x.score,
                    "date": int(x.created_utc),
                    "subreddit": str(x.subreddit),
                    "url": f"https://www.reddit.com{x.permalink}",
                    "url_old": f"https://old.reddit.com{x.permalink}",
                    "url_link": x.url,
                    "type": "Submission",
                    "action": action,
                }
            )
        else:
            content.append(
                {
                    "title": x.link_title,
                    "text": x.body,
                    "author": str(x.author),
                    "score": x.score,
                    "date": int(x.created_utc),
                    "subreddit": str(x.subreddit),
                    "url": f"https://www.reddit.com{x.permalink}",
                    "url_old": f"https://old.reddit.com{x.permalink}",
                    "url_link": x.link_url,
                    "type": "Comment",
                    "action": action,
                }
            )
    return content


def extract_data(reddit, user_config):
    if reddit is None:
        return []
    username = reddit.user.me().name
    user_data = []
    if "comments" in user_config:
        logger.info("Exporting own comments.")
        data = reddit.user.me().comments.new(limit=None)
        user_data += create_dict(data, "Submitted")
    if "submissions" in user_config:
        logger.info("Exporting own submissions (posts).")
        data = reddit.user.me().submissions.new(limit=None)
        user_data += create_dict(data, "Submitted")
    if "upvoted" in user_config:
        logger.info("Exporting upvoted content.")
        data = reddit.user.me().upvoted(limit=None)
        user_data += create_dict(data, "Upvoted")
    if "saved" in user_config:
        logger.info("Exporting saved content.")
        data = reddit.user.me().saved(limit=None)
        user_data += create_dict(data, "Saved")

    # Add data owner in list of dict.
    for item in user_data:
        item.update({"data_username": username})
    return user_data


def export_data(filename, extension, data):
    if not data:
        logger.warning(f"No data to export for {filename}, skipping.")
        return
    filename = filename + "." + extension
    # CSV format : all data fields with header.
    if extension == "csv":
        with open(filename, "w") as f:
            writer = csv.DictWriter(
                f, fieldnames=data[0].keys(), delimiter=";", quoting=csv.QUOTE_MINIMAL
            )
            writer.writeheader()
            writer.writerows(data)
    # TXT format : only urls, in a archivebox-compatible format (list of urls).
    elif extension == "txt":
        with open(filename, "w") as f:
            for i in data:
                f.write(i["url"] + "\n")
                f.write(i["url_old"] + "\n")
                if i["url_link"]:
                    f.write(i["url_link"] + "\n")


def main():
    args = parse_args()
    config = read_config(args.config_file)
    # Check if config is valid with the selected arguments.
    config_valid, config_message = validate_config(config, args)
    if not config_valid:
        logger.error(f"Config is not valid: {config_message}")
        return

    # Get options from CLI arguments and/or config file.
    config_options = config.get("options", {})
    separate_export = args.separate_export or config_options.get(
        "separate_export", False
    )
    archivebox_export = args.archivebox_export or config_options.get(
        "archivebox_export", False
    )

    complete_data = []
    for user in config["users"]:
        logger.info(f"Exporting data for {user['username']}.")
        reddit = reddit_connect(user)
        user_config = user["exports"]
        try:
            user_data = extract_data(reddit, user_config)
            if not user_data:
                logger.warning(f"No data extracted for user {user['username']}.")
            complete_data += user_data
        except Exception as e:
            logger.error(f"Error extracting data for user {user['username']}: {str(e)}")
            continue

    # Export in a folder called "Exports".
    export_folder_name = "Exports"
    timestamp = int(time.time())
    Path(export_folder_name).mkdir(parents=True, exist_ok=True)
    # Separate export, one file per user.
    if separate_export:
        # Split complete_data by users.
        data = collections.defaultdict(list)
        for submission in complete_data:
            data[submission["data_username"]].append(submission)

        split_complete_data = list(data.values())
        for complete_data in split_complete_data:
            username = complete_data[0]["data_username"]
            if archivebox_export:
                filename = f"{export_folder_name}/reddit_export_userdata_{username}_archivebox_{timestamp}"
                export_data(filename, "txt", complete_data)
            else:
                filename = f"{export_folder_name}/reddit_export_userdata_{username}_{timestamp}"
                export_data(filename, "csv", complete_data)
    # Global export.
    else:
        if archivebox_export:
            filename = (
                f"{export_folder_name}/reddit_export_userdata_archivebox_{timestamp}"
            )
            export_data(filename, "txt", complete_data)
        else:
            filename = f"{export_folder_name}/reddit_export_userdata_{timestamp}"
            export_data(filename, "csv", complete_data)

    logger.info("Runtime : %.2f seconds." % (time.time() - start_time))


def parse_args():
    log_format = "%(levelname)s :: %(message)s"
    parser = argparse.ArgumentParser(
        description="reddit_export_userdata. Exports userdata of one or several reddit accounts."
    )
    parser.add_argument(
        "--debug",
        help="Display debugging information.",
        action="store_const",
        dest="loglevel",
        const=logging.DEBUG,
        default=logging.INFO,
    )
    parser.add_argument(
        "-a",
        "--archivebox_export",
        help="Export only a list of urls (old.reddit, www.reddit and external links) in order to be used with archivebox.",
        dest="archivebox_export",
        action="store_true",
    )
    parser.add_argument(
        "-s",
        "--separate_export",
        help="Export data in separate files for each reddit users.",
        dest="separate_export",
        action="store_true",
    )
    parser.add_argument(
        "-c",
        "--config_file",
        help='Path to the config file (default: "config.yaml")',
        type=str,
        default="config.yaml",
    )
    args = parser.parse_args()

    logging.basicConfig(level=args.loglevel, format=log_format)
    return args


if __name__ == "__main__":
    main()
