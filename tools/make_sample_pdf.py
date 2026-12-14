"""
Builds the sample document used by the app: sample_data/the_hive_handbook.pdf

    pip install reportlab
    python tools/make_sample_pdf.py

The PDF is ordinary text (not images), so PyMuPDF can extract it, and each
page covers one topic, which makes it a good RAG demo: questions land on
clearly different pages.
"""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

OUT = Path(__file__).resolve().parent.parent / "sample_data" / "the_hive_handbook.pdf"

HONEY = colors.HexColor("#F5A623")
DARK = colors.HexColor("#2B2118")
SOFT = colors.HexColor("#FFF6E5")
MUTED = colors.HexColor("#6B5E50")

body = ParagraphStyle("body", fontName="Helvetica", fontSize=10.5, leading=15.5, textColor=DARK, spaceAfter=7, alignment=TA_LEFT)
h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=22, leading=27, textColor=DARK, spaceAfter=4)
kicker = ParagraphStyle("kicker", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=HONEY, spaceAfter=2)
h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=DARK, spaceBefore=8, spaceAfter=4)
lead = ParagraphStyle("lead", parent=body, fontSize=12, leading=18, textColor=MUTED, spaceAfter=10)
callout_style = ParagraphStyle("callout", parent=body, fontSize=10, leading=14.5, spaceAfter=0)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=2, spaceAfter=4)


def callout(title, text):
    """A shaded 'Did you know?' box."""
    t = Table([[Paragraph(f"<b>{title}</b><br/>{text}", callout_style)]], colWidths=[165 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SOFT),
        ("LINEBEFORE", (0, 0), (0, -1), 3, HONEY),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return KeepTogether([Spacer(1, 4), t, Spacer(1, 8)])


def chapter(number, title, intro):
    return [Paragraph(f"CHAPTER {number}", kicker), Paragraph(title, h1), Paragraph(intro, lead)]


def bullets(items):
    return [Paragraph(i, bullet, bulletText="•") for i in items]


cell = ParagraphStyle("cell", parent=body, fontSize=9.5, leading=12.5, spaceAfter=0)
cell_head = ParagraphStyle("cellhead", parent=cell, fontName="Helvetica-Bold")


def table(rows, widths):
    # Wrap every cell in a Paragraph so long text wraps instead of overflowing.
    rows = [[Paragraph(str(v), cell_head if r == 0 else cell) for v in row] for r, row in enumerate(rows)]
    t = Table(rows, colWidths=[w * mm for w in widths])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9.5),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 9.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), DARK),
        ("BACKGROUND", (0, 0), (-1, 0), SOFT),
        ("LINEBELOW", (0, 0), (-1, 0), 1, HONEY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#E8DCCB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def P(text):
    return Paragraph(text, body)


story = []

# ---------------------------------------------------------------- cover ---
story += [
    Spacer(1, 40 * mm),
    Paragraph("A SHORT, FRIENDLY GUIDE", kicker),
    Paragraph("The Hive Handbook", ParagraphStyle("cover", parent=h1, fontSize=38, leading=44)),
    Paragraph("How honeybees live, work, talk and make honey", lead),
    Spacer(1, 8 * mm),
    P("A single honeybee colony is one of nature's most organised societies: tens of thousands of insects "
      "that build their own city, run a food industry, defend their home, and even give each other directions. "
      "This handbook explains how it all works, in plain language."),
    Spacer(1, 6 * mm),
    Paragraph("Inside", h2),
    *bullets([
        "Chapter 1. Meet the honeybee",
        "Chapter 2. Queen, workers and drones",
        "Chapter 3. A worker's life, job by job",
        "Chapter 4. The waggle dance",
        "Chapter 5. From nectar to honey",
        "Chapter 6. Wax, comb, propolis and royal jelly",
        "Chapter 7. Seasons, swarms and winter",
        "Chapter 8. Bees and people",
        "Quick facts",
    ]),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 1 ---
story += chapter(1, "Meet the honeybee",
                 "Honeybees are just a handful of the world's roughly 20,000 known bee species, but they are the ones we know best.")
story += [
    P("The western honeybee, <i>Apis mellifera</i>, is the species kept by most beekeepers around the world. "
      "It originally came from Africa, Europe and western Asia, and people have since carried it to every continent except Antarctica. "
      "A close relative, the eastern honeybee <i>Apis cerana</i>, is kept in parts of Asia."),
    P("Most of the world's bee species do not live like honeybees at all. The majority are solitary: a single female builds a small nest, "
      "stocks it with pollen and lays her eggs, with no queen and no workers. Bumblebees are social, but their colonies are small, "
      "usually a few dozen to a few hundred bees, and in temperate climates only the new queens survive the winter."),
    P("A honeybee colony, by contrast, is large and lives for years. A healthy colony in summer holds roughly 20,000 to 80,000 bees, "
      "almost all of them female workers, plus a single queen and, in the warm months, a few hundred to a few thousand male drones."),
    Paragraph("Body basics", h2),
    P("Like all insects, a honeybee has three body parts: the head, the thorax and the abdomen. The head carries two antennae for smell and touch, "
      "two large compound eyes and three small simple eyes called ocelli. The thorax carries six legs and four wings. "
      "The wings beat about 200 to 230 times per second, which produces the familiar buzz, and a worker typically flies at around 25 km/h (15 mph)."),
    callout("Did you know?", "Honeybees can see ultraviolet light, which people cannot. Many flowers have ultraviolet patterns, "
            "sometimes called nectar guides, that point bees toward the nectar."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 2 ---
story += chapter(2, "Queen, workers and drones",
                 "A colony has three kinds of bee, called castes. Each looks different and has a different job.")
story += [
    table([
        ["", "Queen", "Worker", "Drone"],
        ["Sex", "Female", "Female", "Male"],
        ["Number per colony", "Usually 1", "20,000 to 80,000", "Hundreds to a few thousand (summer)"],
        ["Main job", "Lays all the eggs", "Everything else", "Mate with queens from other colonies"],
        ["Typical lifespan", "2 to 5 years", "About 5 to 6 weeks in summer; several months in winter", "A few weeks to a few months"],
        ["Sting?", "Yes, smooth; can sting repeatedly", "Yes, barbed", "No sting"],
    ], [32, 38, 52, 48]),
    Spacer(1, 8),
    Paragraph("The queen", h2),
    P("The queen is the mother of almost every bee in the hive. At the peak of the season she can lay up to about 2,000 eggs a day. "
      "She lays fertilised eggs, which become females (workers or new queens), and unfertilised eggs, which become males (drones). "
      "She also releases chemical signals called pheromones that keep the colony calm and organised and tell the workers she is alive and well."),
    P("A queen mates only during a short period early in her life, on one or a few mating flights, usually with around 10 to 20 drones. "
      "She stores the sperm in an organ called the spermatheca and uses it for the rest of her life."),
    Paragraph("Workers", h2),
    P("Workers are females that normally do not lay eggs. They do all the work: cleaning, nursing young, building comb, guarding, and foraging. "
      "A worker's sting is barbed. When she stings a mammal with thick, elastic skin, such as a person, the sting stays in the skin, "
      "and she dies soon afterward."),
    Paragraph("Drones", h2),
    P("Drones are larger than workers, with big eyes that help them spot queens in flight. They do not collect food, make wax or defend the hive, "
      "and they have no sting. Their only role is to mate with a young queen from another colony, and a drone dies right after mating. "
      "In autumn, workers stop feeding the remaining drones and push them out of the hive."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 3 ---
story += chapter(3, "A worker's life, job by job",
                 "A worker's job changes as she gets older. Scientists call this age polyethism. The ages below are typical, not fixed rules.")
story += [
    table([
        ["Age (days)", "Job", "What she does"],
        ["1 to 3", "Cleaner", "Cleans the cell she hatched from and nearby cells, so they can be reused."],
        ["3 to 12", "Nurse", "Feeds larvae with brood food and royal jelly made in glands in her head."],
        ["12 to 18", "Builder", "Produces wax from glands on her abdomen and builds and repairs comb."],
        ["12 to 20", "Food handler", "Takes nectar from foragers, processes it into honey and stores pollen."],
        ["18 to 21", "Guard", "Stands at the entrance and checks the smell of arriving bees, chasing off intruders."],
        ["21+", "Forager", "Flies out for nectar, pollen, water and plant resin until the end of her life."],
    ], [26, 30, 114]),
    Spacer(1, 8),
    P("The schedule is flexible. If the colony suddenly loses many foragers, some younger bees start foraging early. "
      "If nurses are missing, some older bees can go back to nursing. This flexibility is one reason colonies are so resilient."),
    P("Foraging is the most dangerous job and wears bees out quickly. A summer worker usually lives about five to six weeks, "
      "and her wings become ragged from flying. Workers that are born in late autumn do far less flying and brood rearing, "
      "and they can live for four to six months, carrying the colony through the winter."),
    callout("How far do they fly?", "Foragers usually work within about 3 km of the hive, but they can travel 6 km or more "
            "when food is scarce. A single forager may visit 50 to 100 flowers on one trip."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 4 ---
story += chapter(4, "The waggle dance",
                 "Honeybees can tell their sisters where to find food, how far away it is, and in which direction. They do it by dancing.")
story += [
    P("The Austrian scientist Karl von Frisch decoded the honeybee dance language. His work on bee communication and senses "
      "earned him a share of the Nobel Prize in Physiology or Medicine in 1973."),
    Paragraph("The round dance", h2),
    P("When food is close to the hive, typically within about 50 to 100 metres, a returning forager performs a round dance: "
      "she runs in small circles, turning one way and then the other. It tells the other bees there is good food nearby, "
      "and they find it using the smell of the flowers on the dancer's body."),
    Paragraph("The waggle dance", h2),
    P("For food farther away, the forager performs the waggle dance on the vertical surface of the comb, in the dark hive. "
      "She runs straight forward while waggling her abdomen from side to side, then loops back around to the start, "
      "alternating left and right loops, so the path looks like a figure eight."),
    *bullets([
        "<b>Direction:</b> the angle of the straight waggle run, measured from straight up on the comb, matches the angle between "
        "the sun's direction and the food source. Waggling straight up means 'fly toward the sun'.",
        "<b>Distance:</b> the longer the waggle run lasts, the farther away the food is. Roughly, each second of waggling stands for about one kilometre, "
        "though the exact value differs between colonies.",
        "<b>Quality:</b> the better the food source, the more enthusiastically and the more times she dances.",
    ]),
    P("Bees even correct for the sun moving across the sky. A forager that keeps dancing for a long time slowly changes "
      "the angle of her dance to match the sun's new position."),
    callout("Not only food", "Scout bees use the same dance when a swarm is looking for a new home. Scouts dance for the "
            "cavities they have found, and the swarm chooses the site that gathers the most support."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 5 ---
story += chapter(5, "From nectar to honey",
                 "Honey is nectar that bees have concentrated and changed so that it keeps almost forever.")
story += [
    P("Nectar is a sugary liquid made by flowers. It is mostly water, often 60 to 80 percent. A forager sucks it up with her tongue, "
      "called the proboscis, and carries it home in a special stomach called the honey stomach or crop, which is separate from her digestive stomach."),
    Paragraph("Five steps from flower to jar", h2),
    *bullets([
        "<b>1. Collect.</b> A forager fills her honey stomach with nectar. An enzyme called invertase starts splitting sucrose into glucose and fructose.",
        "<b>2. Hand over.</b> Back at the hive, she passes the nectar mouth to mouth to younger house bees, which add more enzymes.",
        "<b>3. Spread.</b> House bees spread the nectar thinly in wax cells.",
        "<b>4. Dry.</b> Bees fan their wings to move warm air through the hive, evaporating water until the honey is about 17 to 18 percent water.",
        "<b>5. Seal.</b> When a cell is full and ripe, bees cap it with a thin layer of wax.",
    ]),
    P("Ripe honey is too sugary and too acidic for most bacteria and moulds to grow in. Another enzyme the bees add, glucose oxidase, "
      "slowly produces small amounts of hydrogen peroxide, which adds to this protection. That is why honey stored in a sealed jar "
      "can stay edible for many years."),
    P("Making honey takes enormous effort. A single worker makes only about one twelfth of a teaspoon of honey in her whole life. "
      "To make about 500 grams (one pound) of honey, a colony's foragers together fly tens of thousands of kilometres and visit "
      "on the order of two million flowers."),
    callout("Why does honey crystallise?", "Honey contains more sugar than water can normally hold. Over time glucose comes out "
            "of solution as crystals. Crystallised honey is not spoiled. Warming the jar gently in warm water melts the crystals again."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 6 ---
story += chapter(6, "Wax, comb, propolis and royal jelly",
                 "Besides honey, bees make several other remarkable materials.")
story += [
    Paragraph("Beeswax and comb", h2),
    P("Young workers make beeswax from four pairs of glands on the underside of the abdomen. The wax appears as tiny white flakes, "
      "which the bees chew and shape into comb. Making wax is expensive: bees need to eat several kilograms of honey to make one kilogram of wax."),
    P("Comb is built from hexagonal cells. Hexagons fit together without gaps and use the least wax for the storage space they create, "
      "so the honeycomb shape is extremely efficient. The same cells are used to store honey and pollen and to raise young bees, called brood."),
    Paragraph("Propolis, the bee glue", h2),
    P("Propolis is a sticky material that bees make from resin they collect from tree buds and bark, mixed with wax. "
      "They use it to seal cracks, narrow the hive entrance, and coat the inside of the nest. It has antimicrobial properties "
      "and helps protect the colony from disease."),
    Paragraph("Royal jelly and how a queen is made", h2),
    P("Royal jelly is a protein-rich food made in glands in the heads of nurse bees. All young larvae get some for their first days. "
      "A larva chosen to become a queen is fed large amounts of royal jelly for her whole development, in a special large cell that hangs down "
      "like a peanut shell, called a queen cell."),
    P("Queen and worker larvae come from the same kind of fertilised egg. Diet makes the difference: the queen-to-be develops working ovaries "
      "and a larger body. A queen develops from egg to adult in about 16 days, a worker in about 21 days, and a drone in about 24 days."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 7 ---
story += chapter(7, "Seasons, swarms and winter",
                 "A colony behaves like one large organism that grows, reproduces and survives the cold together.")
story += [
    Paragraph("Swarming: how colonies reproduce", h2),
    P("A colony reproduces by swarming, usually in late spring or early summer when it is crowded and food is plentiful. "
      "Workers raise several new queens. Before the first of them emerges, the old queen leaves with roughly half of the workers. "
      "The swarm hangs as a cluster on a branch while scout bees search for a new home, then flies there together."),
    P("Swarming bees have filled up on honey before leaving and have no home to defend, so swarms are usually quite gentle. "
      "Back in the original hive, the first new queen to emerge normally kills her rival queens and then takes over."),
    Paragraph("Keeping the nest warm", h2),
    P("Bees keep the brood area of the nest at about 34 to 35 °C, close to human body temperature, whatever the weather outside. "
      "When it is too hot, they fan their wings and spread water droplets to cool the nest by evaporation. "
      "When it is too cold, they generate heat by shivering their flight muscles without moving their wings."),
    Paragraph("The winter cluster", h2),
    P("Honeybees do not hibernate. In winter they form a tight ball called the winter cluster around the queen. "
      "Bees on the inside shiver to make heat, while bees on the outside form an insulating layer, and they slowly swap places. "
      "The cluster eats stored honey for energy and moves across the comb to reach new stores. A colony in a cold climate may need "
      "around 20 to 30 kilograms of honey to survive the winter."),
    callout("Cleansing flights", "Bees avoid emptying their bowels inside the hive. During winter they hold it for weeks and wait "
            "for a mild, sunny day to make short cleansing flights."),
    PageBreak(),
]

# ------------------------------------------------------------ chapter 8 ---
story += chapter(8, "Bees and people",
                 "People have collected honey for thousands of years, and today bees matter even more for the food we grow.")
story += [
    Paragraph("A long history", h2),
    P("A rock painting in the Cuevas de la Araña near Valencia, Spain, made roughly 8,000 years ago, shows a person collecting honey "
      "from a wild nest. Ancient Egyptians kept bees in clay and mud hives, and archaeologists have found pots of honey in Egyptian tombs."),
    P("Modern beekeeping took off after 1851, when the American beekeeper Lorenzo Langstroth described the 'bee space': a gap of about "
      "6 to 9 mm that bees leave open rather than filling with comb or propolis. Building hives with removable wooden frames spaced by this gap "
      "let beekeepers inspect colonies and harvest honey without destroying the comb."),
    Paragraph("Pollination", h2),
    P("When bees visit flowers, pollen sticks to their hairy bodies and is carried from flower to flower, fertilising the plants. "
      "Roughly three quarters of the world's leading food crop types benefit at least partly from animal pollination, "
      "including apples, almonds, blueberries, cherries and coffee. Wild bees and other insects do much of this work, and managed honeybees "
      "are moved between farms to pollinate crops such as almonds."),
    Paragraph("Threats and how to help", h2),
    P("Bee colonies face several pressures. The parasitic Varroa mite feeds on bees and spreads viruses, and it is one of the biggest "
      "problems for beekeepers. Other threats include loss of flowering habitat, some pesticides, poor nutrition and climate change. "
      "Around 2006, beekeepers in the United States began reporting colony collapse disorder, in which most worker bees suddenly disappear from a hive."),
    *bullets([
        "Plant a variety of flowers that bloom from spring to autumn.",
        "Leave some lawn uncut and let clover and dandelions flower.",
        "Avoid spraying pesticides on plants while they are in flower.",
        "Buy honey from local beekeepers.",
    ]),
    PageBreak(),
]

# ----------------------------------------------------------- quick facts ---
story += [Paragraph("REFERENCE", kicker), Paragraph("Quick facts", h1), Spacer(1, 4)]
story += [table([
    ["Fact", "Value"],
    ["Scientific name of the western honeybee", "Apis mellifera"],
    ["Known bee species worldwide", "About 20,000"],
    ["Bees in a strong summer colony", "About 20,000 to 80,000"],
    ["Eggs a queen can lay per day", "Up to about 2,000"],
    ["Development time, egg to adult", "Queen about 16 days, worker about 21, drone about 24"],
    ["Worker lifespan", "About 5 to 6 weeks in summer, 4 to 6 months in winter"],
    ["Queen lifespan", "Usually 2 to 5 years"],
    ["Wing beats per second", "About 200 to 230"],
    ["Flying speed", "About 25 km/h (15 mph)"],
    ["Usual foraging range", "Within about 3 km, sometimes 6 km or more"],
    ["Water content of ripe honey", "About 17 to 18 percent"],
    ["Honey made by one worker in her life", "About 1/12 of a teaspoon"],
    ["Brood nest temperature", "About 34 to 35 °C"],
    ["Who decoded the waggle dance", "Karl von Frisch (Nobel Prize, 1973)"],
    ["Who described the 'bee space'", "Lorenzo Langstroth, 1851"],
], [85, 85])]
story += [Spacer(1, 10), Paragraph("Figures are typical values. They vary with the bee subspecies, the climate and the season.",
                                   ParagraphStyle("note", parent=body, fontSize=9, textColor=MUTED))]


def decorate(canvas, doc):
    """Honey-coloured band at the top and a page footer."""
    canvas.saveState()
    canvas.setFillColor(HONEY)
    canvas.rect(0, A4[1] - 6 * mm, A4[0], 6 * mm, stroke=0, fill=1)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 12 * mm, "The Hive Handbook")
    canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {doc.page}")
    canvas.restoreState()


OUT.parent.mkdir(exist_ok=True)
SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm, topMargin=20 * mm, bottomMargin=22 * mm,
                  title="The Hive Handbook", author="RAG Explainer sample").build(story, onFirstPage=decorate, onLaterPages=decorate)
print("wrote", OUT)
