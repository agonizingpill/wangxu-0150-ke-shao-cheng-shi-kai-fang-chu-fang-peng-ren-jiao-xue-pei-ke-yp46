"""Operating permissions and route names for the service."""
from domain import kitchen_skills, station_blocks, lesson_slots, learner_profiles, learning_paths

ALL = ('admin', 'operator', 'viewer')
TEAM = ('admin', 'operator')
ADMIN = ('admin',)

OPERATIONS = {
    'register-kitchen-skill': (kitchen_skills.register, TEAM),
    'revise-kitchen-skill': (kitchen_skills.revise, TEAM),
    'withdraw-kitchen-skill': (kitchen_skills.withdraw, ADMIN),
    'browse-kitchen-skill': (kitchen_skills.browse, ALL),
    'revisions-kitchen-skill': (kitchen_skills.revisions, TEAM),
    'get-kitchen-skill': (kitchen_skills.current, ALL),
    'skill-prerequisite-closure': (kitchen_skills.evaluate, ALL),
    'register-station-block': (station_blocks.register, TEAM),
    'revise-station-block': (station_blocks.revise, TEAM),
    'withdraw-station-block': (station_blocks.withdraw, ADMIN),
    'browse-station-block': (station_blocks.browse, ALL),
    'revisions-station-block': (station_blocks.revisions, TEAM),
    'get-station-block': (station_blocks.current, ALL),
    'teaching-station-slots': (station_blocks.evaluate, ALL),
    'register-lesson-slot': (lesson_slots.register, TEAM),
    'revise-lesson-slot': (lesson_slots.revise, TEAM),
    'withdraw-lesson-slot': (lesson_slots.withdraw, ADMIN),
    'browse-lesson-slot': (lesson_slots.browse, ALL),
    'revisions-lesson-slot': (lesson_slots.revisions, TEAM),
    'get-lesson-slot': (lesson_slots.current, ALL),
    'lesson-resource-check': (lesson_slots.evaluate, ALL),
    'register-kitchen-learner': (learner_profiles.register, TEAM),
    'revise-kitchen-learner': (learner_profiles.revise, TEAM),
    'withdraw-kitchen-learner': (learner_profiles.withdraw, ADMIN),
    'browse-kitchen-learner': (learner_profiles.browse, ALL),
    'revisions-kitchen-learner': (learner_profiles.revisions, TEAM),
    'get-kitchen-learner': (learner_profiles.current, ALL),
    'learner-curriculum-state': (learner_profiles.evaluate, ALL),
    'register-learning-path': (learning_paths.register, TEAM),
    'revise-learning-path': (learning_paths.revise, TEAM),
    'withdraw-learning-path': (learning_paths.withdraw, ADMIN),
    'browse-learning-path': (learning_paths.browse, ALL),
    'revisions-learning-path': (learning_paths.revisions, TEAM),
    'get-learning-path': (learning_paths.current, ALL),
    'recommend-kitchen-path': (learning_paths.evaluate, ALL),
}

# Mutable evidence, revocations and revisions must be checked on every request.
NO_REPLAY = frozenset(OPERATIONS)
