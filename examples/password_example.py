import argparse

from switchbotpy import Bot

def main(config):
    """set / change / remove the password of a switchbot example"""

    # initialize bot (with its current password, if it has one)
    bot = Bot(bot_id=0, mac=config.mac, name="bot0")
    if config.password:
        bot.encrypted(password=config.password)

    if config.new_password:
        print("set password..." if not config.password else "change password...")
        bot.set_password(config.new_password)
    else:
        print("remove password...")
        bot.set_password(None)

    # the bot instance now uses the new password (or none)
    print("check: battery", bot.get_settings()["battery"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mac", help="mac address of switchbot")
    parser.add_argument("--password", help="current password of switchbot (if it has one)")
    parser.add_argument("--new-password", help="new password of switchbot (empty: remove the password)")
    args = parser.parse_args()
    if not args.mac:
        args.mac = input("Enter mac address of switchbot: ")
    if args.new_password is None:
        args.new_password = input("Enter new password (empty to remove the password): ")

    main(config=args)
