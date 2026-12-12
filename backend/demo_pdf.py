"""Generate a deterministic fictional Voyago-style file; no real student data."""
from io import BytesIO
from reportlab.pdfgen.canvas import Canvas


def demo_pdf(same_place=False):
    """same_place: the school stop is followed, with no driving step between, by a second school (PRD 7.4.5)."""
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
        riders, stops = (2, 3) if same_place else (1, 2)
        line(f'Riders: {riders} Stops: {stops} Start Time: {start} End Time: {end} (1 min) Distance: 0.1 km')
        line('Schools: DEMO SCHOOL (SYN)')
        line('Time Action Description (Load)(Crossing) Dir Distance')
        row(start, 'Start', 'EXAMPLE RD', 'NE', '0 m')
        row(start, 'Stop 1', f'1 EXAMPLE RD ({riders})', '', '0 m', True)
        text('SYN:', 10); text('JK', 85); text('Example, Fictional*', 146)
        y -= 15
        if same_place:
            text('SYN:', 10); text('SK', 85); text('Sample, Second', 146)
            y -= 15
        text('SYNTHETIC SAMPLE ONLY', 146)
        y -= 15
        row(start, 'Continue', 'EXAMPLE RD', 'NE', '100 m')
        row(end, 'Stop 2', 'DEMO SCHOOL ACC (1)', '', '0 m', True)
        if same_place:
            row(end, 'Stop 3', 'SECOND SCHOOL ACC (1)', '', '0 m', True)
        row(end, 'End', 'EXAMPLE RD', '', '0 m')
        y -= 15
    line('* = Met at Bus, ^ = Bus Patroller')
    text('Generated: 2026-12-04 7:00 AM 1 of 1')
    c.save()
    return stream.getvalue()


def demo_busplanner_pdf(run='SYN.001'):
    """Deterministic fictional BusPlanner-style 'Run Directions Report' (browser print); no real data."""
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792), invariant=1)

    def text(value, x, top, bold=False):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', 7)
        c.drawString(x, 792 - top - 6, value)

    def furniture(page):
        text('1/1/26, 7:00 AM', 24, 16)
        text('BusPlanner', 331, 16)
        text('file:///C:/synthetic/report.htm', 24, 769)
        text(f'{page}/2', 577, 769)
        text(f'Route: V00 Run: {run}', 235, 30 if page == 2 else 89, True)

    def row(top, time, action, desc, direction, distance, bold=False):
        for x, value in [(42, time), (117, action), (177, desc), (439, direction), (489, distance)]:
            if value:
                text(value, x, top, bold)

    def student(top, grade, name):
        text('SYN:', 43, top)
        text(grade, 63, top)
        text(name, 170, top)

    furniture(1)
    text('Run Directions Report', 34, 49, True)
    text('Driver: Operator: Voyago Capacity: 70 Vehicle: SYNTHETIC', 34, 103)
    text('Description: Fictional development sample', 34, 111)
    text('Schools: DEMO SCHOOL (SYN)', 34, 119)
    text(f'Run: {run} Description: AM DEMO Frequency: MTWRF', 34, 137)
    text('Riders: 3 Stops: 3 Start Time: 7:00 AM End Time: 7:10 AM (10.0 min) Distance: 1.10 km', 34, 145)
    text('Schools: DEMO SCHOOL', 34, 153)
    text('Comment 1 FICTIONAL COMMENT', 34, 161, True)
    text('Time Action Description (Load) Dir Distance', 42, 171, True)
    row(181, '7:00 AM', 'Start', 'EXAMPLE RD', 'SE', '0 km')
    row(191, '7:01 AM', 'Stop 1', 'EXAMPLE RD AT SAMPLE AVE (SE) (2)', '', '0 km', True)
    student(202, 'KG', 'Example, Fictional*')
    student(212, '3', 'Sample, Person')
    row(222, '7:01 AM', 'Continue', 'EXAMPLE RD', 'SE', '0.50 km')
    row(230, '', 'Sharp Right', 'SAMPLE AVE', 'SW', '0.30 km')
    row(240, '7:05 AM', 'Stop 2', '1 SAMPLE AVE (1)', '', '0 km', True)
    c.showPage()
    furniture(2)
    student(46, 'JK', 'Another, Example*')
    row(56, '7:05 AM', 'Left', 'DEMO CRES', 'NW', '0.30 km')
    row(66, '7:08 AM', 'Stop 3', 'DEMO SCHOOL ACC (3)', '', '0 km', True)
    row(77, '7:08 AM', '', '', '', '')
    row(87, '7:10 AM', 'End', 'DEMO CRES', '', '0 km')
    text('* = Met at Bus', 34, 95)
    c.save()
    return stream.getvalue()
