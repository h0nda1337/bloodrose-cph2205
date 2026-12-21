"""Generate only resource overlays for the two installed setup packages."""
from pathlib import Path
from html import escape
from collections import defaultdict
import json
import re

HERE = Path(__file__).resolve().parent
COLORS = json.loads((HERE / "palette.json").read_text())["colors"]
assert len(set(COLORS)) == 12 and all(re.fullmatch(r"#[0-9A-F]{6}", c) for c in COLORS)
(ink, dark, surface, raised, shade, brown, mid, deep, copper, accent, paper, quiet) = COLORS
NS = "http://schemas.android.com/apk/res/android"
SPECS = {
    "Moto": ("com.ape.setupwizard", "b990f32b26902c29e6a5a0b20b0cfcc6f6b27ce9a8c87ee2e93c174594eb1cea"),
    "Google": ("com.google.android.setupwizard", "d04136544dfa9deced08e348fe69450388ea3bb595e867c7a05192059f184adf")
}


def ratio(a, b):
    def luma(rgb):
        def linear(c):
            return c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4
        return sum(w*linear(c/255) for w,c in zip((.2126,.7152,.0722),bytes.fromhex(rgb[1:])))+.05
    x,y = luma(a),luma(b)
    return max(x,y)/min(x,y)


def gradients():
    # Original artwork for this profile. An upper copper glow melts into espresso.
    positions=(0,.17,.30,.41,.54,.65,.76,.88,1)
    stops="\n".join(f'    <item android:offset="{t}" android:color="{c}"/>'
                    for t,c in zip(positions, COLORS[8::-1]))
    return f'''<gradient xmlns:android="{NS}" android:type="radial"
    android:centerX="48" android:centerY="0" android:gradientRadius="823">
{stops}
</gradient>'''


def vector(ref):
    return f'''<vector xmlns:android="{NS}" android:height="916dp" android:width="412dp"
    android:viewportWidth="412" android:viewportHeight="916">
    <path android:pathData="M0 0H412V916H0Z" android:fillColor="@{ref}"/>
</vector>'''


def scheme(names):
    c = {}
    def put(value, *keys):
        for name in keys:
            if name in names:
                if name in c and c[name] != value:
                    raise ValueError("Conflicting colors for "+name)
                c[name] = value

    # The partner's welcome page uses a dark background in both configurations.
    put(accent, "welcome_start_button_bg_color", "emergency_call_text_color")
    put(paper, "welcome_title_font_color","welcome_title_text_color","button_text_color_welcome")
    put(mid, "welcome_start_button_bg_color_highlight")
    # Partner-config API. The button label and the button face must remain independent.
    put(ink, "setup_design_layout_bg_color","setup_compat_footer_bar_bg_color",
        "setup_compat_navigation_bar_bg_color","setup_compat_footer_primary_button_text_color")
    put(dark, "setup_design_header_area_background_color")
    put(raised, "setup_compat_footer_button_disabled_bg_color","setup_compat_navigation_bar_divider_color")
    put(accent, "setup_design_content_link_text_color","setup_design_description_link_text_color",
        "setup_compat_footer_primary_button_bg_color","setup_compat_footer_secondary_button_text_color")
    put(paper, "setup_design_header_text_color","setup_design_content_text_color")
    put(quiet, "setup_design_description_text_color","setup_compat_primary_button_disabled_text_color",
        "setup_compat_secondary_button_disabled_text_color")
    put(surface,"setup_compat_footer_secondary_button_bg_color")
    put(copper, "setup_notification_bg_color")
    # Moto pages and setup-specific Material components.
    put(ink, "background_color","black_color","btn_primary","sud_system_button_text","sud_system_background_surface")
    put(dark, "header_background","sud_system_surface","birthdate_keyboard_background")
    put(surface, "btn_secondary_bg","sud_glif_edit_text_bg_dark_color")
    put(raised, "divider_bg_color","sud_system_dividing_line","line_gray")
    put(brown, "btn_ripple_primary","btn_ripple_secondary")
    put(accent, "bleen","bleen_dark","colorAccent","colorLink","btn_primary_bg","btn_secondary",
        "button_color","button_color_dark","btn_bg_blue","btn_bg_blue_dark","privacy_color",
        "btn_bg_data","btn_bg_data_dark","lenovo_primary_color","text_color_blue","sud_system_button_surface",
        "sud_system_fallback_accent","sud_system_hyperlink_text","sud_system_accent_icon_text_button")
    put(paper,"title","white_color","sud_system_primary_text","spinner_item_text_color",
        "navigation_button_text_color","btn_secondary_black")
    put(quiet,"text_color_gray","content","btn_disable_color","birthdate_keyboard_text_color_disable",
        "sud_system_secondary_text","sud_system_tertiary_text_inactive","colorEditTextInactive")
    # Leave illustration art, brand assets, transparent states, selectors and safety/error colors intact.
    for prefix in ("sud_", "suw_"):
        for mode in ("dark","light"):
            def role(value,*keys):
                put(value,*(prefix+k.replace("$",mode) for k in keys))
            role(ink,"glif_background_color_$","color_background_$","glif_window_bg_$_color","glif_v3_nav_bar_color_$","navbar_bg_$")
            role(dark,"glif_v3_dialog_background_color_$")
            role(surface,"glif_edit_text_bg_$_color")
            role(paper,"glif_v3_text_color_$","primary_default_text_$")
            role(quiet,"secondary_default_text_$","inactive_default_$")
            role(accent,"color_accent_$","color_accent_glif_$","color_accent_glif_v3_$",
                 "dynamic_color_accent_glif_v3_$","link_color_$","progress_bar_color_$","list_item_icon_color_$")
            for kind in ("switch_", "dynamic_switch_"):
                role(accent,kind+"thumb_on_$")
                role(quiet,kind+"thumb_off_$")
                role(deep,kind+"track_on_$")
                role(raised,kind+"track_off_$")
    put(accent,"suw_color_accent_glif_v3","sud_dynamic_color_accent_glif_v3","sud_switch_thumb_on")
    put(quiet,"sud_switch_thumb_off")
    put(deep,"sud_switch_track_on")
    put(raised,"sud_switch_track_off")
    return c


def generate(name, inventory, root):
    target=SPECS[name][0]
    def write(rel,text):
        path=root/rel
        path.parent.mkdir(exist_ok=True,parents=True)
        with path.open("x",encoding="utf-8") as out:
            out.write(text.strip()+"\n")

    resources={}
    for block in inventory.split("    resource ")[1:]:
        m=re.match(r"0x[0-9a-f]+ (\w+)/(\w+)",block)
        if m:
            resources[m.groups()] = set(re.findall(r"^      \(([^)]*)\) ",block,re.M))
    selected=scheme({key for ty,key in resources if ty=="color"})
    assert len(selected)>=65
    package = "com.bloodrose.wizard."+name.lower()
    write("AndroidManifest.xml",f'''<manifest xmlns:android="{NS}" package="{package}" android:versionCode="1">
    <overlay android:targetPackage="{target}" android:priority="999" android:isStatic="true"/>
    <application android:hasCode="false"/>
</manifest>''')
    values=defaultdict(list)
    def item(kind,k,value):
        for config in (resources[kind,k] | {""}):
            if not re.fullmatch(r"(?:night-)?v3[134]|night|",config):
                raise ValueError((k,config))
            values[config].append(f'    <{kind} name="{k}">{escape(value)}</{kind}>')
    for key,color in sorted(selected.items()):
        item("color",key,color)
    assert ("drawable","welcome_bg") in resources
    if name=="Moto":
        assert ("drawable","welcome_bg_0") in resources
        write("res/drawable/welcome_bg_0.xml",gradients())
        write("res/drawable/welcome_bg.xml",vector("drawable/welcome_bg_0"))
    else:
        assert ("style","WelcomeBottomButtonTheme") in resources
        assert selected["welcome_start_button_bg_color"]==accent
        assert selected["welcome_title_text_color"]==paper
        for k in ("setup_compat_light_navigation_bar","setup_compat_light_status_bar"):
            item("bool",k,"false")
        values[""].append(f'''    <style name="WelcomeBottomButtonTheme">
        <item name="android:textColor">{quiet}</item>
        <item name="android:colorControlNormal">{quiet}</item>
    </style>''')
        write("res/color/bloodrose_halo.xml",gradients())
        write("res/drawable/welcome_bg.xml",vector("color/bloodrose_halo"))
    for config, lines in values.items():
        subdir="values"+("-"+config if config else "")
        write("res/"+subdir+"/theme.xml","<resources>\n"+"\n".join(lines)+"\n</resources>")
    return dict(target=target,package=package,configs=sorted(values),colors=selected)

