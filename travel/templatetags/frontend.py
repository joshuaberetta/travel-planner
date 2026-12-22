from django import template

from travel import assets

register = template.Library()


@register.simple_tag
def app_styles():
    return assets.styles()


@register.simple_tag
def app_scripts():
    return assets.scripts()
