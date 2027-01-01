"""GPS value codecs: signed decimal degrees/metres and EXIF XMP notation."""
from decimal import Decimal, localcontext
from fractions import Fraction
import re

GPS_CODECS = {'degrees-to-xmp-latitude', 'degrees-to-xmp-longitude', 'altitude-and-reference'}


def number(value):
    if type(value) not in (int, float, Decimal):
        raise ValueError('GPS values must be finite numbers')
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('GPS values must be finite numbers')
    return result


def validate(value, codec):
    value = number(value)
    limit = 90 if codec == 'degrees-to-xmp-latitude' else 180
    if codec != 'altitude-and-reference' and not -limit <= value <= limit:
        raise ValueError(f'GPS coordinate must be between {-limit} and {limit}')
    return value


def decode_coordinate(text, codec):
    latitude = codec == 'degrees-to-xmp-latitude'
    match = re.fullmatch(r'\s*(\d+)\s*,\s*(\d+(?:\.\d+)?)\s*(?:,\s*(\d+(?:\.\d+)?)\s*)?([NSEW])\s*', text)
    if not match or match[4] not in ('NS' if latitude else 'EW'):
        raise ValueError('Invalid XMP GPS coordinate or hemisphere')
    degrees, minutes = Decimal(match[1]), Decimal(match[2])
    seconds = Decimal(match[3]) if match[3] else Decimal(0)
    if minutes >= 60 or seconds >= 60 or (match[3] and '.' in match[2]):
        raise ValueError('Invalid GPS minutes/seconds')
    with localcontext() as context:
        context.prec = max(50, len(text) + 10)
        value = degrees + minutes / 60 + seconds / 3600
    if match[4] in 'SW':
        value = value.copy_negate()
    return validate(value, codec)


def encode_coordinate(value, codec):
    value = validate(value, codec)
    hemisphere = ('S' if value < 0 else 'N') if codec == 'degrees-to-xmp-latitude' else ('W' if value < 0 else 'E')
    absolute = value.copy_abs()
    degrees = int(absolute)
    with localcontext() as context:
        context.prec = max(50, len(value.as_tuple().digits) + 10)
        minutes = (absolute - degrees) * 60
    return f'{degrees},{format(minutes, "f")}{hemisphere}'


def decode_altitude(text, reference):
    if reference not in ('0', '1'):
        raise ValueError('GPSAltitudeRef must be 0 or 1')
    if not re.fullmatch(r'\d+(?:/\d+|\.\d+)?', text):
        raise ValueError('GPSAltitude must be a nonnegative rational')
    try:
        fraction = Fraction(text)
        with localcontext() as context:
            context.prec = max(50, len(text) + 10)
            value = Decimal(fraction.numerator) / Decimal(fraction.denominator)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('Invalid GPS altitude rational') from exc
    return value.copy_negate() if reference == '1' else value


def encode_altitude(value):
    value = number(value)
    fraction = Fraction(value.copy_abs())
    return f'{fraction.numerator}/{fraction.denominator}', '1' if value < 0 else '0'
