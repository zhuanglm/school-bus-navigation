"""Generate a deterministic fictional Voyago-style file; no real student data."""
from io import BytesIO
from reportlab.pdfgen.canvas import Canvas


def demo_pdf():
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792), invariant=1)
    y = 760

    def text(value, x=10, bold=False, size=9):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
        c.drawString(x, y, value)

    def line(value):
        nonlocal y
        text(value)
        y -= 15

    def row(time, action, desc, direction, distance, bold=False):
        nonlocal y
        for x, value in [(10, time), (85, action), (146, desc), (370, direction), (490, distance)]:
            text(value, x=x, bold=bold)
        y -= 15

    line('Route Directions')
    line('Route: V00')
    line('Driver: Operator: Voyago Capacity: 70 Vehicle: SYNTHETIC')
    line('Description: Fictional development sample')
    line('Schools: DEMO SCHOOL (SYN)')
    for code, start, end, desc in [('SYN.001', '7:00 AM', '7:01 AM', 'AM'),
                                   ('SYN.101', '3:00 PM', '3:01 PM', 'PM')]:
        line(f'Run: {code} Description: {desc} DEMO Frequency: MTWRF')
        line(f'Riders: 1 Stops: 2 Start Time: {start} End Time: {end} (1 min) Distance: 0.1 km')
        line('Schools: DEMO SCHOOL (SYN)')
        line('Time Action Description (Load)(Crossing) Dir Distance')
        row(start, 'Start', 'EXAMPLE RD', 'NE', '0 m')
        row(start, 'Stop 1', '1 EXAMPLE RD (1)', '', '0 m', True)
        text('SYN:', 10); text('JK', 85); text('Example, Fictional*', 146)
        y -= 15
        text('SYNTHETIC SAMPLE ONLY', 146)
        y -= 15
        row(start, 'Continue', 'EXAMPLE RD', 'NE', '100 m')
        row(end, 'Stop 2', 'DEMO SCHOOL ACC (1)', '', '0 m', True)
        row(end, 'End', 'EXAMPLE RD', '', '0 m')
        y -= 15
    line('* = Met at Bus, ^ = Bus Patroller')
    text('Generated: 2026-12-04 7:00 AM 1 of 1')
    c.save()
    return stream.getvalue()
