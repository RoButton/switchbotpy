import argparse

from switchbotpy import Bot

def main(config):
    """press / switch switchbot example"""

    # initialize bot
    bot = Bot(bot_id=0, mac=config.mac, name="bot0")
    if config.password:
        bot.encrypted(password=config.password)

    if config.switch:
        # switch on / off (extend / retract arm), requires dual state mode (see settings_example.py)
        bot.switch(switch_on=config.switch == "on")
    else:
        # execute press command
        bot.press()



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mac", help="mac address of switchbot")
    parser.add_argument("--password", help="password of switchbot")
    parser.add_argument("--switch", help="switch on / off instead of pressing (dual state mode)", choices=["on", "off"])
    args = parser.parse_args()
    if not args.mac:
        args.mac = input("Enter mac address of switchbot: ")

    main(config=args)
