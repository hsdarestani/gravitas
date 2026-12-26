"""SI units. A sliding body with Coulomb friction and a 6 m observation track."""
from math import atan, ceil, cos, degrees, radians, sin, sqrt


class Incline:
    controls = {
        'angle': ('Angle', 0, 60, 1, '°'),
        'mass': ('Mass', .5, 10, .5, 'kg'),
        'gravity': ('Gravity', 1, 25, .01, 'm/s²'),
        'static': ('Static friction μs', 0, 1, .01, ''),
        'kinetic': ('Sliding friction μk', 0, 1, .01, ''),
    }
    defaults = dict(angle=15, mass=2, gravity=9.81, static=.4, kinetic=.24)
    targets = ('block', 'weight', 'parallel', 'normal', 'inward', 'friction')

    def validate(self, p):
        if p['kinetic'] > p['static']:
            raise ValueError('kinetic friction exceeds static')

    def forces(self, p, velocity=0):
        theta = radians(p['angle'])
        weight = p['mass'] * p['gravity']
        normal, pull = weight*cos(theta), weight*sin(theta)
        held = velocity == 0 and pull <= p['static']*normal + 1e-10
        drag = pull if held else p['kinetic']*normal
        return dict(weight=weight, normal=normal, parallel=pull, inward=normal,
                    friction=drag, acceleration=(pull-drag)/p['mass'], held=held)

    def observe(self, p, data):
        from .demonstrations import number
        v = number(data['v'], 0, 20)
        forces = self.forces(p, v)
        return dict(forces, static_limit=p['static']*forces['normal'],
                    critical_angle=degrees(atan(p['static'])), speed=v, distance=number(data['x'], 0, 6),
                    seconds=number(data['t'], 0, 86400))

    def trial(self, p):
        a = self.forces(p)['acceleration']
        return dict(settings=p, acceleration=a, finish_seconds=sqrt(12/a) if a else None)

    def plan(self, p):
        f = self.forces(p)
        critical = degrees(atan(p['static']))
        reason = ('Static friction balances the downhill pull.' if f['held']
                  else 'The downhill pull exceeds the limit of static friction.')
        yield p, 'block', False, (
            f"Will this {p['mass']:g} kg block slide? Watch it on a {p['angle']:g}° slope. "
            f"Predict the outcome, then compare it with the force arrows."), False
        yield p, 'weight', False, (
            f"Gravity pulls straight down with {f['weight']:.2f} N. Only part of that pull acts along the track."), False
        yield p, 'normal', False, (
            f"The surface pushes outward with {f['normal']:.2f} N, balancing the inward component of weight. "
            "Those two arrows cancel."), False
        yield p, 'parallel', True, (
            f"Downhill pull is {f['parallel']:.2f} N. Static friction can supply up to "
            f"{p['static']*f['normal']:.2f} N. {reason}"), False
        if not f['held']:
            flat = dict(p, angle=int(critical/2))
            yield flat, 'friction', True, (
                f"Lower the ramp to {flat['angle']}°. From rest, the downhill force now fits within "
                f"the static limit. Sliding starts above {critical:.2f}°."), False
        elif p['static']:
            yield p, 'friction', False, (
                f"Only {f['friction']:.2f} N of friction is needed here. "
                f"Above {critical:.2f}°, the ratio of downhill pull to normal force exceeds μs."), False
        # Construct a controlled pair above the slip threshold, even for
        # learner-selected extremes. Keep mass and gravity fixed throughout.
        angle = min(60, max(ceil(critical)+12, int(p['angle'])+10))
        if angle == p['angle']:
            angle = 58
        rough = dict(p, angle=angle)
        if not p['kinetic']:
            rough.update(static=max(.35, p['static']), kinetic=.2)
            angle = max(32, angle)
            rough['angle'] = angle
        smooth = dict(rough, static=0, kinetic=0)
        if p['kinetic'] == 0:
            first, second = smooth, rough
        else:
            first, second = rough, smooth
        a, b = self.trial(first), self.trial(second)
        yield first, 'parallel', True, (
            f"At {angle}° the downhill component is {self.forces(first)['parallel']:.2f} N. "
            f"With sliding friction coefficient {first['kinetic']:g}, acceleration is {a['acceleration']:.2f} m/s². "
            "What will changing the surface do?"), False
        yield second, 'friction' if second['kinetic'] else 'parallel', True, (
            f"Same slope, {'rougher' if second['kinetic'] else 'frictionless'} surface. "
            f"Friction now takes {self.forces(second)['friction']:.2f} N from the downhill pull. "
            f"Acceleration is {b['acceleration']:.2f} m/s²."), True
        slow, fast = sorted([a, b], key=lambda row: row['acceleration'])
        yield rough, 'friction', False, (
            f"The model predicts a six-metre descent in {slow['finish_seconds']:.2f} s with friction and {fast['finish_seconds']:.2f} s without. "
            "Friction reduces the net force. Would changing the mass change the time?"), True
        other = dict(rough, mass=p['mass']*2 if p['mass'] <= 5 else max(.5, round(p['mass']) / 2))
        yield other, 'weight', True, (
            f"At {other['mass']:g} kg the predicted time is {slow['finish_seconds']:.2f} s. "
            "Both the downhill force and sliding friction scale with mass, so mass cancels in F ÷ m. "
            "Try a different gravity in Explore."), True
