import argparse

from switchbotpy import Bot

def main(config):
    """settings switchbot example"""

    # initialize bot
    bot = Bot(bot_id=0, mac=config.mac, name="bot0")
    if config.password:
        bot.encrypted(password=config.password)

    # execute get settings command
    print("get settings...")
    settings = bot.get_settings()
    print("  battery: ", settings["battery"])
    print("  firmware: ", settings["firmware"])
    print("  hold seconds: ", settings["hold_seconds"])
    print("  timer count: ", settings["n_timers"])
    print("  dual state mode: ", settings["dual_state_mode"])
    print("  inverse direction: ", settings["inverse_direction"])

    # execute set settings commands

    # adjust hold time
    if config.hold is not None:
        print("set hold time...")
        bot.set_hold_time(sec=config.hold)

    # adjust mode and inverse (keep the current value of what is not given)
    if config.mode is not None or config.inverse is not None:
        if config.mode is None:
            dual = settings["dual_state_mode"]
        else:
            dual = config.mode == 'dual'

        inverse = settings["inverse_direction"] if config.inverse is None else config.inverse

        print("set mode... (note: this deletes all timers of the switchbot)")
        bot.set_mode(dual_state=dual, inverse=inverse)



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mac", help="mac address of switchbot")
    parser.add_argument("--password", help="password of switchbot")
    parser.add_argument("--hold", help="press hold seconds of switchbot", type=int)
    mode_choices = ['standard', 'dual']
    parser.add_argument("--mode", help="mode of switchbot", choices=mode_choices)
    parser.add_argument("--inverse", help="inverse direction", action=argparse.BooleanOptionalAction)
    args = parser.parse_args()
    if not args.mac:
        args.mac = input("Enter mac address of switchbot: ")

    if args.hold is None:
        try:
            args.hold = int(input("Enter hold seconds (skip with enter): "))
        except ValueError:
            pass
    if args.mode is None:
        mode = input("Enter switchbot mode [standard/dual] (skip with enter): ")
        if mode in mode_choices:
            args.mode = mode

    if args.inverse is None:
        inverse = input("Inverse? [y/n] (skip with enter): ")
        inverse = inverse.lower().strip()
        if inverse == 'y':
            args.inverse = True
        elif inverse == 'n':
            args.inverse = False

    main(config=args)