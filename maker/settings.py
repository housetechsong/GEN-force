"""All numbers and names that steer the work, in one place."""

from __future__ import annotations

from dataclasses import replace

from renderer_client import RenderOptions

# Our improvements. With all of them off the miner works exactly like forge3d.
CALL_DROP_WAITS: tuple[int, ...] = (5, 10, 20, 40)  # seconds before a request is sent again after a lost connection, () = off
KEEP_FINISHED = True  # an error that would come again in every try, after the module is finished, does not cost the module
CHECK_PICTURES = True  # asks again for a render that arrives damaged
RENDER_BUSY_MOST = 360  # stops waiting for a busy renderer after this many tries, about an hour, 0 = waits forever
SKIP_BAD_TEXTS = True  # leaves out entries of the visible words that have the wrong form
HEAL_POINTS = True  # takes broken points (NaN) out of a module; one of them stops the centring and scaling
LEAN_WIDER = True  # the last choice of the lean also tries large steps and less lean
SECOND_STRONG = True  # photos that are not ABOVE_SIZE also get two strong edits, paid by one line and some last passes
SECOND_SOFTER = True  # the second strong edit may also look slightly worse to the rater, like the first one
SIDE_TURN = True
LEAN_RULES = True  # the last choice of the lean also works when the wrapper still leans the object by its own rules
EARLY_PASSES = True  # short edits by LUNA also after the first small step, the rater picks the best one or none
THIRD_STRONG = False  # a third strong edit when the credits allow it, in place of the second small step

# Models
SOL = "gpt-6.2-sol"
SOL_OLD = "gpt-6.1-sol"  # takes over when SOL or CAREFUL is out of order
CAREFUL = "gpt-6.2-astra"  # takes over when FINISHER is out of order; the standby schedule asks for it by this name
FINISHER = "gpt-6.3-astra"  # the first version and the strong edits
TERRA = "gpt-6.1-terra"  # compares versions in the first steps, and writes some of the last passes
LUNA = "gpt-6-luna"  # writes most of the last passes

# Most output tokens that a request asks for
OUTPUT_BY_EFFORT = {"xhigh": 44000, "max": 64000}
OUTPUT_USUAL = 32768
OUTPUT_CAREFUL = 8000
OUTPUT_CAREFUL_REWRITE = 18000
OUTPUT_FINISHER = 30000
OUTPUT_READ_TEXT = 16384
OUTPUT_REVIEW = 8192
OUTPUT_FACE_ON = 2048
OUTPUT_SPEED = 20000
OUTPUT_ASK = 2048  # one question that compares two versions
OUTPUT_ASK_LATE = 1024  # the same after a strong edit, when credits are short
OUTPUT_LEAN = 4096
OUTPUT_LEAN_LEAST = OUTPUT_LEAN // 2
OUTPUT_CAMERA = 2500
OUTPUT_SHEET = 3000
OUTPUT_PASS = {LUNA: 22000, TERRA: 6000}
OUTPUT_HARD_LIMIT = 46000  # nothing above this is ever sent
SMALLEST_REWRITE = 20000
SMALLEST_EDIT = 10000

# How much output is set aside for a rewrite by SOL, by effort
HELD_REWRITE = {"high": 8000, "xhigh": 20000, "max": 30000}  # on top of the module's own length
HELD_EDIT = {"high": 9000, "xhigh": 26000, "max": 26000}
# The next output cap follows the last output: SLOPE x tokens + MARGIN, at least FLOOR
CAP_SLOPE, CAP_MARGIN, CAP_FLOOR = 1.2, 6000, 12000

# Room for the text and the thinking of FINISHER: growth x tokens of the module + THINKING, at least the third number
FINISHER_THINKING = 6500
FINISHER_REWRITE = (1.15, 18000)
FINISHER_EDIT = (0.75, 14000)

# Room for a strong edit: (cap to start with, smallest cap that is still worth sending)
STRONG_ROOM = {"high": (22000, 11500), "medium": (11000, 6000)}
STRONG_ROOM_SOL = (14000, 9000)
STRONG_THINKING = 5500  # a short module needs no more than its own length and this
STRONG_NEED = 11500
STRONG_NEED_LATER = 10000  # the second strong edit may be smaller
STRONG_FIRST_MOST = 14000  # for the first strong edit when a second one follows
STRONG_GROWN = 4500  # tokens that the first strong edit adds to the request for the second one
# The request tells how long the reply may be: the cap without room for thinking, at most the usual length
STRONG_TEXT, STRONG_TEXT_FIRST = 12000, 8000
STRONG_TEXT_THINKING = {"high": 4500, "medium": 1000}
STEP_OUTPUT = 12000  # what a line edit in the first steps is expected to write
RATED_OUTPUT = 200  # what an answer of TERRA is expected to take
CAMERA_KEEPS_ROOM = 14500  # output of a strong edit that the questions about the camera must leave room for
CAMERA_KEEPS_SECOND = 6000  # the same for the second strong edit

# Expected size of later modules and edits
CHARS_PER_TOKEN_OF_CODE = 2.85
MODULE_GROWTH = 1.15
EDIT_SHARE_LEAST = 0.4
EDIT_SHARE_GUESS = 0.6
EDIT_TEXT_CHARS = 2533  # length of the text around the module in an edit request, used in estimates
# Expected (thinking, other input) of a step in the standby schedule
STEP_TOKENS = {(SOL, "xhigh"): (10712, 9125), (SOL, "high"): (748, 9575), (SOL, "max"): (14600, 9125)}
STEP_QUESTION = 15731  # credits that one comparison really costs

# The strong step near the end of the standby schedule, which may use the last credits
LAST_STRONG_STEP = 11
LAST_STRONG_OUTPUT = 6000
LAST_STRONG_ASK = 1500

# Request ids
ID_DRAFT = 1
ID_DRAFT_AGAIN = 50
ID_STEP = 100  # times the number of the step, counted from 1
ID_REPAIR = 5000
ID_RESEND = 7000
ID_COMPARE = 9000
ID_LINES = 9200
ID_REVIEW = 9401
ID_PASS = 9710
ID_EARLY_PASS = 9740
ID_SPEED = 9770
ID_UNSTRETCH = (9790, 9791)
ID_FACE_ON = 9960
ID_LEAN = 9962
ID_CAMERA = 9963
ID_CAMERA_SIDE = 9964
ID_CAMERA_HEIGHT = 9965
ID_TEXT_CHECK = 9984
ID_TEXT_READ = 9985
ID_FOLLOWS_CAMERA = 10000

# Who compares two versions, before and after the strong edits begin
JUDGE_QUICK, JUDGE_CAREFUL = (TERRA, "medium"), (SOL, "high")

# Comparing two versions. A penalty is a whole number, and a gap is how much smaller that of the new version is.
JUDGE_ANGLES = ("slightly left of the front", "slightly right of the front")
LINE_ANGLES = (*JUDGE_ANGLES, "the front, from slightly below", "the front, from slightly above")
JUDGE_DRAW = 0.7  # a new version may be this much worse and still replace the old one
JUDGE_DRAW_STRONG = 1.5  # the same after a strong edit

# The rater (maker/rater), which needs no request
RATER_UNSURE = 1e-4  # gaps this close to the limit are computed again in double precision
RATER_WORK = 12_000.0  # most arithmetic for one photo
RATER_AT_ONCE = 4  # photos that are rated at the same time
RATINGS_LAST = 3  # a base for the last choice and the leans needs this many
RATINGS_UNDO = 9  # with fewer left, a strong edit is kept without a rating

# The last choice between the finished version and the last passes
KEPT_AFTER_EARLY = 2  # last passes that the steps before must leave credits for, when there were early ones
GLANCE_KEPT = 4  # versions that the first network lets through to all three
PASS_LEAST = 0.1  # a last pass must be better by this much
PASS_TRIES = 4  # versions of one reply: whole, or without one of its edits
LEAN_STEPS, STEEPEST_LEAN = (4, 8, 12), 38
LEAN_PRICE = 0.09 / 65  # a lean of d degrees more must be better by this times d squared
LEAN_STEPS_WIDER, LEAN_STEPS_LESS = (4, 8, 12, 16, 22, 30), (8, 15, 22)
LEAN_PRICE_MOST = 0.1  # with LEAN_WIDER, more lean never has to be better by more than this
LEAN_PRICE_LESS = 0.15  # and less lean always by this

SIDE_TURNS = ((-25, -45), (25, 45))
SIDE_GAIN = 0.2
SIDE_WORK = 3_000.0

PARTS_FIRST_STEPS = (2, 3, 4)  # these check the parts first when the photo's object is hard to tell from its background

# Validator limits
VERTEX_LIMIT = 250_000
VERTEX_GOAL = 240_000
SLOW_LOOPS_SHOWN = 4
CAMERA_REPAIRS = 2  # repairs of versions that follow the camera, for one photo

# Line edits: finding out which ones break a module
RESCUE_POINTED = 4
RESCUE_TRIES = 24

# Renders: at most RENDER_CAP different ones, with some kept back for the last steps
RENDER_CAP = 76
ROOM_STEPS = 18
ROOM_PAINTED = 24
ROOM_EARLY = 46  # what the short edits after the first small step must leave
ROOM_LEAN = 25
ROOM_LAST = 6
ROOM_PASSES = 8
ROOM_CHOICE = 2
WALK_BACK_RENDERS = 4
LIGHTER_CHECKS = 24

# Waiting after a failure, in seconds
RENDER_WAITS = (5, 10, 20, 40, 60, 60)
RENDER_GATEWAY_WAITS = (5, 10, 15, 20)
RENDER_GATEWAY_CODES = (500, 502, 504)
RENDER_TIMEOUT_RETRIES = 2
RENDER_THROTTLE_RETRIES = 60
RENDER_GIVE_UPS = 4
RENDER_DAMAGED_TRIES = 4
CALL_TIMEOUT_TRIES = 6
CALL_OVERLOAD_WAITS = (5, 10, 15, 20)
CALL_OVERLOAD_WAITS_SPARED = (5,)  # when another model can take over
CALL_CAPTURE_FAILED = "Recorded witness capture failed"
CALL_CAPTURE_RETRIES = 1  # for one photo
CALL_RECORDED_FAILURES = (CALL_CAPTURE_FAILED, "Unusable provider response")
CALL_OVERLOAD_SIGNS = (
    *CALL_RECORDED_FAILURES, "currently overloaded", "server_is_overloaded", "HTTP 429", "HTTP 5",
    "Error code: 500", "Error code: 502", "Error code: 503", "Error code: 504", "Bad Gateway", "Gateway Timeout",
)  # fmt: skip
CALL_LOGIN_SIGNS = ("credential", "subscription")
FINISHER_LOSSES = 2  # after this many lost requests FINISHER counts as out of order

# A flat object that the photo shows face-on
FLAT_HEIGHT = 0.21  # the draft lies: its height is under this share of its width
STANDING_HEIGHT = 0.5
FLAT_PHOTO_HEIGHT = 0.6

# Photos of this size are taken from above, all others from a lower camera
ABOVE_SIZE = (1328, 1328)

# Cameras
FRONT = RenderOptions(
    thetas=(30, 330, 0, 0), phis=(0, 0, 15, -30), img_size=1024, gap=0, bg_color="ffffff", lighting="neutral"
)
FRONT_HALF = replace(FRONT, img_size=512)
AROUND = RenderOptions(lighting="neutral")
STRAIGHT = RenderOptions(thetas=(0,), phis=(0,), img_size=384, gap=0, bg_color="ffffff", lighting="neutral")
STRAIGHT_SIDE = replace(STRAIGHT, thetas=(90,))
RISING = replace(STRAIGHT, thetas=(0, 0, 0, 0, 0), phis=(0, -10, -20, -30, -40), img_size=256)
FAR_PAIR = replace(STRAIGHT, thetas=(0, 90), phis=(0, 0), img_size=256, cam_radius=80.0, cam_fov_deg=0.93)
# The two sheets on which a model finds the photo's camera
SHEET_PAPER = "e6e6e2"
SHEET_SIDES = (-75, -60, -45, -30, -15, 0, 15, 30, 45, 60, 75)
SHEET_HEIGHTS = (-5, 0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60)
ROUND = replace(
    FRONT,
    thetas=tuple(float(side % 360) for side in SHEET_SIDES),
    phis=(0.0,) * len(SHEET_SIDES),
    img_size=512,
    bg_color=SHEET_PAPER,
)
UPWARD = replace(
    FRONT,
    thetas=(0.0,) * len(SHEET_HEIGHTS),
    phis=tuple(0.0 - height for height in SHEET_HEIGHTS),
    img_size=384,
    cam_radius=5.0,
    cam_fov_deg=17.0,
    bg_color=SHEET_PAPER,
)
