# -*- coding: utf-8 -*-
import sys
from urllib.parse import parse_qsl

# from modules.logger import logger


def routing():
    params = dict(parse_qsl(sys.argv[1], keep_blank_values=True))
    _get = params.get
    mode = _get("mode", "check_for_update")
    if mode == "widget_monitor":
        from modules.widget_utils import widget_monitor

        return widget_monitor(params.get("list_id"))

    if "actions" in mode:
        from modules import actions

        return exec("actions.%s(params)" % mode.split(".")[1])

    if mode == "check_for_update":
        from modules.version_monitor import check_for_update

        return check_for_update(_get("skin_id"))

    if mode == "check_for_profile_change":
        from modules.version_monitor import check_for_profile_change

        return check_for_profile_change(_get("skin_id"))

    if mode == "manage_widgets":
        from modules.cpath_maker import CPaths

        return CPaths(_get("cpath_setting")).manage_widgets()

    if mode == "manage_main_menu_path":
        from modules.cpath_maker import CPaths

        return CPaths(_get("cpath_setting")).manage_main_menu_path()

    if mode == "starting_widgets":
        from modules.cpath_maker import starting_widgets

        return starting_widgets()

    if mode == "remake_all_cpaths":
        from modules.cpath_maker import remake_all_cpaths

        return remake_all_cpaths()

    if mode == "search_input":
        from modules.search_utils import SPaths

        return SPaths().search_input()

    if mode == "voice_search":
        from modules.search_utils import SPaths

        return SPaths().voice_search()

    if mode == "remove_all_spaths":
        from modules.search_utils import SPaths

        return SPaths().remove_all_spaths()

    if mode == "re_search":
        from modules.search_utils import SPaths

        return SPaths().re_search()

    if mode == "open_search_window":
        from modules.search_utils import SPaths

        return SPaths().open_search_window()

    if mode == "set_api_key":
        from modules.OMDb import set_api_key

        return set_api_key()

    if mode == "wizard_refresh_status":
        from modules.thoxtv_wizard import refresh_status

        return refresh_status()

    if mode == "wizard_auth_alldebrid":
        from modules.thoxtv_wizard import auth_alldebrid

        return auth_alldebrid()

    if mode == "wizard_auth_trakt":
        from modules.thoxtv_wizard import auth_trakt

        return auth_trakt()

    if mode == "wizard_check_system":
        from modules.thoxtv_wizard import check_system

        return check_system()

    if mode == "surprise_me":
        from modules.surprise_me import run_surprise_me

        return run_surprise_me()

    if mode == "open_profiles":
        from modules.profiles_manager import open_profiles

        return open_profiles()

    if mode == "create_profile":
        from modules.profiles_manager import create_profile

        return create_profile()

    if mode == "switch_profile":
        from modules.profiles_manager import switch_profile

        return switch_profile(_get("profile_id"))

    if mode == "sync_profile_trakt":
        from modules.profiles_manager import sync_profile_trakt

        return sync_profile_trakt()

    if mode == "manage_profiles":
        from modules.profiles_manager import manage_profiles

        return manage_profiles()
