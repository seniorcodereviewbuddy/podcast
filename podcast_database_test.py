import datetime
import os
import pathlib
import shutil
import tempfile
import typing
import unittest
from unittest import mock

from sqlalchemy.orm import Session

import full_podcast_episode
import models
import podcast_database
import podcast_episode
import podcast_show
import test_utils


def file_contents(file: pathlib.Path) -> str:
    with open(file, "r", encoding="utf-8") as f:
        return f.read()


def saved_shows(
    file: pathlib.Path,
) -> list[tuple[str, int | None, list[tuple[str, int, int, int]]]]:
    """Return (folder name, next_index, episodes) for every show saved in |file|."""
    engine = models.get_engine(file)
    try:
        with Session(engine) as session:
            return [
                (
                    show.folder_name,
                    show.next_index,
                    [
                        (x.path, x.episode_index, x.duration, x.modification_time)
                        for x in show.episodes
                    ],
                )
                for show in session.query(models.ShowModel)
            ]
    finally:
        engine.dispose()


class TestPodcastDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._root_directory = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._root_directory.name)

    def tearDown(self) -> None:
        self._root_directory.cleanup()

    def _create_podcast_show(
        self,
        podcast_dir: pathlib.Path,
        priority: int,
        episodes: list[str],
        episodes_start_time: int,
    ) -> podcast_show.PodcastShow:
        podcast_folder = pathlib.Path(self.root, podcast_dir)
        os.mkdir(podcast_folder)

        test_file = os.path.join(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE)
        for i, episode in enumerate(episodes):
            episode_path = pathlib.Path(podcast_folder, episode)

            shutil.copyfile(
                test_file,
                podcast_folder.joinpath(episode_path),
            )

            new_time = episodes_start_time + 100 * i
            os.utime(episode_path, (new_time, new_time))

        return podcast_show.PodcastShow(podcast_folder, priority)

    def test_save_and_load_empty(self) -> None:
        database = podcast_database.PodcastDatabase([], False)

        database_file = pathlib.Path(self.root, "database.sqlite")
        database.save(database_file)
        self.assertEqual([], saved_shows(database_file))

        self.assertEqual(0, database.load(database_file))

    def test_load_missing_database(self) -> None:
        database_file = pathlib.Path(self.root, "database.sqlite")
        database = podcast_database.PodcastDatabase([], False)

        self.assertEqual(
            0, database.load(database_file, pathlib.Path(self.root, "podcast.db"))
        )
        self.assertFalse(database_file.exists())

    def test_save_and_load_basic(self) -> None:
        episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_élè.mp3"]
        show = self._create_podcast_show(
            pathlib.Path("known_folder"), podcast_show.P1, episodes, 666
        )
        database = podcast_database.PodcastDatabase([show], False)
        database.update_podcasts(allow_prompt=False)

        database_file = pathlib.Path(self.root, "database.sqlite")
        # Save twice, to ensure saving replaces what was there.
        database.save(database_file)
        database.save(database_file)

        want = [
            (
                str(show.podcast_folder.joinpath(episode)),
                index + 1,
                test_utils.TEST_FILE_LENGTH_IN_SECONDS,
                666 + 100 * index,
            )
            for index, episode in enumerate(episodes)
        ]
        self.assertEqual([("known_folder", 4, want)], saved_shows(database_file))

        loaded_show = podcast_show.PodcastShow(show.podcast_folder, podcast_show.P1)
        loaded = podcast_database.PodcastDatabase([loaded_show], False)
        self.assertEqual(1, loaded.load(database_file))
        self.assertEqual(4, loaded_show.next_index)
        self.assertEqual(
            [x.path for x in show.episodes], [x.path for x in loaded_show.episodes]
        )

        # Delete the folder and ensure we save nothing.
        shutil.rmtree(show.podcast_folder)
        database.update_podcasts()
        database.save(database_file)
        self.assertEqual([], saved_shows(database_file))

    def test_save_and_load_podcast_removed(self) -> None:
        show = podcast_show.PodcastShow(
            pathlib.Path(self.root, "known_folder"), podcast_show.P1
        )
        database_file = pathlib.Path(self.root, "database.sqlite")
        podcast_database.PodcastDatabase([show], False).save(database_file)

        # Now try to load the podcast database without this podcast and don't remove it.
        database = podcast_database.PodcastDatabase([], False)
        with self.assertRaises(podcast_database.DatabaseLoadingError):
            database.load(database_file, user_input_function=lambda x: "don't remove")

        self.assertEqual(
            0, database.load(database_file, user_input_function=lambda x: "REMOVE")
        )

        # Ensure we now save an empty database.
        database.save(database_file)
        self.assertEqual([], saved_shows(database_file))

    def test_failed_save_keeps_previous_contents(self) -> None:
        show = podcast_show.PodcastShow(
            pathlib.Path(self.root, "known_folder"), podcast_show.P1
        )
        show.next_index = 5
        database = podcast_database.PodcastDatabase([show], False)
        database_file = pathlib.Path(self.root, "database.sqlite")
        database.save(database_file)

        with mock.patch.object(show, "save_to_db", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                database.save(database_file)

        self.assertEqual([("known_folder", 5, [])], saved_shows(database_file))

    def test_import_legacy_text_database(self) -> None:
        episode_path = pathlib.Path(self.root, "show_1", "podcast_élè.mp3")
        text_file = pathlib.Path(self.root, "podcast.db")
        text = (
            "3\n"
            f"show_1\nshow_1\n9\n1\n{episode_path}\n7\n60\n1000\n"
            f"removed\nremoved\n2\n1\n{episode_path}\n1\n60\n1000\n"
            "show_2\nshow_2\n488\n0\n"
        )
        text_file.write_text(text, encoding="utf-8")

        # A database that exists but has no shows shouldn't prevent the import.
        database_file = pathlib.Path(self.root, "database.sqlite")
        podcast_database.PodcastDatabase([], False).save(database_file)

        def shows() -> list[podcast_show.PodcastShow]:
            return [
                podcast_show.PodcastShow(pathlib.Path(self.root, name), podcast_show.P1)
                for name in ("show_1", "show_2")
            ]

        database = podcast_database.PodcastDatabase(shows(), False)
        self.assertEqual(2, database.load(database_file, text_file, lambda x: "REMOVE"))
        database.save(database_file)

        want = [
            ("show_1", 9, [(str(episode_path), 7, 60, 1000)]),
            ("show_2", 488, []),
        ]
        self.assertEqual(want, saved_shows(database_file))
        self.assertEqual(text, text_file.read_text(encoding="utf-8"))

        # Once there are saved shows, the text database is no longer used.
        text_file.write_text("not a database", encoding="utf-8")
        database = podcast_database.PodcastDatabase(shows(), False)
        self.assertEqual(2, database.load(database_file, text_file))

    def test_legacy_text_database_is_not_imported_again(self) -> None:
        text_file = pathlib.Path(self.root, "podcast.db")
        text_file.write_text("1\nshow\nshow\n3\n0\n", encoding="utf-8")
        database_file = pathlib.Path(self.root, "database.sqlite")

        show = podcast_show.PodcastShow(
            pathlib.Path(self.root, "show"), podcast_show.P1
        )
        database = podcast_database.PodcastDatabase([show], False)
        self.assertEqual(1, database.load(database_file, text_file))
        database.save(database_file)

        # The show's folder doesn't exist, so this drops it and saves no shows.
        database.update_podcasts()
        database.save(database_file)
        self.assertEqual([], saved_shows(database_file))

        show = podcast_show.PodcastShow(
            pathlib.Path(self.root, "show"), podcast_show.P1
        )
        database = podcast_database.PodcastDatabase([show], False)
        self.assertEqual(0, database.load(database_file, text_file))
        self.assertIsNone(show.next_index)

    def test_update_podcasts_without_preprocess(self) -> None:
        folder = pathlib.Path(self.root, "show")
        folder.mkdir()
        preprocess = mock.Mock()
        show = podcast_show.PodcastShow(folder, podcast_show.P1, preprocess=preprocess)
        database = podcast_database.PodcastDatabase([show], False)

        database.update_podcasts(run_preprocess=False)
        preprocess.assert_not_called()

        database.update_podcasts()
        preprocess.assert_called_once()

    def test_get_podcast_episodes_by_priority(self) -> None:
        known_folder = pathlib.Path(self.root, "known_folder")
        known_folder.mkdir()

        podcast_shows = [
            podcast_show.PodcastShow(known_folder, podcast_show.P1),
        ]

        episodes_names = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        expected_selected_episodes = []
        now = 666
        for index, episode_name in enumerate(episodes_names):
            full_path = pathlib.Path(known_folder, episode_name)
            utime = now + 100 * index

            expected_selected_episodes.append(
                full_podcast_episode.FullPodcastEpisode(
                    index=index + 1,
                    path=full_path,
                    podcast_show_name=podcast_shows[0].podcast_name,
                    speed=podcast_shows[0].speed,
                    archive=podcast_shows[0].archive,
                    modification_time=datetime.datetime.fromtimestamp(utime),
                    duration=datetime.timedelta(
                        seconds=test_utils.TEST_FILE_LENGTH_IN_SECONDS
                    ),
                )
            )

            shutil.copyfile(
                pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
                full_path,
            )
            os.utime(full_path, (utime, utime))

        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        results = database.get_podcast_episodes_by_priority(
            datetime.timedelta(seconds=test_utils.TEST_FILE_LENGTH_IN_SECONDS - 1),
            user_prompt=lambda x: True,
        )
        self.assertEqual(expected_selected_episodes[0:1], results)

        results = database.get_podcast_episodes_by_priority(
            datetime.timedelta(seconds=test_utils.TEST_FILE_LENGTH_IN_SECONDS * 2 - 1),
            user_prompt=lambda x: True,
        )
        self.assertEqual(
            expected_selected_episodes[0:2],
            results,
        )

        results = database.get_podcast_episodes_by_priority(
            datetime.timedelta(hours=10), user_prompt=lambda x: True
        )
        self.assertEqual(
            expected_selected_episodes,
            results,
        )

    def test_get_podcast_episodes_by_priority_test_ignore(self) -> None:
        known_folder = pathlib.Path(self.root, "known_folder")
        episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        show = self._create_podcast_show(known_folder, podcast_show.P1, episodes, 666)
        podcast_shows = [show]

        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        results = database.get_podcast_episodes_by_priority(
            datetime.timedelta(hours=10), user_prompt=lambda x: True
        )

        self.assertEqual(3, len(results))
        self.assertEqual("podcast_1.mp3", os.path.basename(results[0].path))
        self.assertEqual("podcast_2.mp3", os.path.basename(results[1].path))
        self.assertEqual("podcast_3.mp3", os.path.basename(results[2].path))

        first_episode = podcast_shows[0].first_episode()
        results = database.get_podcast_episodes_by_priority(
            datetime.timedelta(hours=10),
            user_prompt=lambda x: True,
            files_to_ignore=[
                (typing.cast(podcast_episode.PodcastEpisode, first_episode)).path
            ],
        )
        self.assertEqual(2, len(results))
        self.assertEqual("podcast_2.mp3", os.path.basename(results[0].path))
        self.assertEqual("podcast_3.mp3", os.path.basename(results[1].path))

        all_episodes = podcast_shows[0].remaining_episodes()
        results = database.get_podcast_episodes_by_priority(
            datetime.timedelta(hours=10),
            user_prompt=lambda x: True,
            files_to_ignore=[x.path for x in all_episodes],
        )
        self.assertFalse(results)

    def test_get_oldest_files(self) -> None:
        known_folder = pathlib.Path(self.root, "known_folder")
        known_folder.mkdir()

        podcast_shows = [
            podcast_show.PodcastShow(known_folder, podcast_show.P1),
        ]

        episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        now = 666
        for index, episode in enumerate(episodes):
            full_path = pathlib.Path(known_folder, episode)
            shutil.copyfile(
                pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
                full_path,
            )
            os.utime(full_path, (now + 100 * index, now + 100 * index))

        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        results = database.get_oldest_files(1)
        self.assertEqual(1, len(results))
        self.assertEqual("podcast_1.mp3", os.path.basename(results[0].path))

        results = database.get_oldest_files(2)
        self.assertEqual(2, len(results))
        self.assertEqual("podcast_1.mp3", os.path.basename(results[0].path))
        self.assertEqual(
            "podcast_2.mp3",
            os.path.basename(results[1].path),
            [str(x) for x in results],
        )

        results = database.get_oldest_files(3)
        self.assertEqual(3, len(results))
        self.assertEqual("podcast_1.mp3", os.path.basename(results[0].path))
        self.assertEqual("podcast_2.mp3", os.path.basename(results[1].path))
        self.assertEqual("podcast_3.mp3", os.path.basename(results[2].path))

        results = database.get_oldest_files(4)
        self.assertEqual(3, len(results), results)
        self.assertEqual("podcast_1.mp3", os.path.basename(results[0].path))
        self.assertEqual("podcast_2.mp3", os.path.basename(results[1].path))
        self.assertEqual("podcast_3.mp3", os.path.basename(results[2].path))

        first_episode = podcast_shows[0].first_episode()
        self.assertTrue(first_episode)
        results = database.get_oldest_files(
            2,
            files_to_ignore=[
                typing.cast(podcast_episode.PodcastEpisode, first_episode).path
            ],
        )
        self.assertEqual(2, len(results))
        self.assertEqual("podcast_2.mp3", os.path.basename(results[0].path))
        self.assertEqual("podcast_3.mp3", os.path.basename(results[1].path))

    def test_get_oldest_files_from_multiple(self) -> None:
        known_folder = pathlib.Path(self.root, "known_folder")
        known_folder.mkdir()
        known_folder_2 = pathlib.Path(self.root, "known_folder_2")
        known_folder_2.mkdir()

        podcast_shows = [
            podcast_show.PodcastShow(known_folder, podcast_show.P2),
            podcast_show.PodcastShow(known_folder_2, podcast_show.P1),
        ]
        episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        now = 666
        for podcast_index, p in enumerate(podcast_shows):
            podcast_time = podcast_index * 1000 + now
            for episode_index, episode in enumerate(episodes):
                full_path = pathlib.Path(p.podcast_folder, episode)
                shutil.copyfile(
                    pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
                    full_path,
                )
                os.utime(
                    full_path,
                    (
                        podcast_time + 100 * episode_index,
                        podcast_time + 100 * episode_index,
                    ),
                )

        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        expected_episodes_by_age = [
            pathlib.Path(known_folder, episodes[0]),
            pathlib.Path(known_folder, episodes[1]),
            pathlib.Path(known_folder, episodes[2]),
            pathlib.Path(known_folder_2, episodes[0]),
            pathlib.Path(known_folder_2, episodes[1]),
            pathlib.Path(known_folder_2, episodes[2]),
        ]

        for i in range(1, len(expected_episodes_by_age) + 1):
            results = database.get_oldest_files(i)
            self.assertEqual(i, len(results))
            for q in range(i):
                self.assertEqual(expected_episodes_by_age[q], results[q].path)

    def test_repeated_path(self) -> None:
        known_folder = pathlib.Path(self.root, "repeated_folder")
        podcast_shows = [
            podcast_show.PodcastShow(known_folder, podcast_show.P1),
            podcast_show.PodcastShow(known_folder, podcast_show.P1),
        ]
        with self.assertRaises(Exception):
            podcast_database.PodcastDatabase(podcast_shows, False)

    def test_stats(self) -> None:
        known_folder = pathlib.Path(self.root, "known_folder")
        known_folder.mkdir()
        known_folder_2 = pathlib.Path(self.root, "known_folder_2")
        known_folder_2.mkdir()

        podcast_shows = [
            podcast_show.PodcastShow(known_folder, podcast_show.P1),
            podcast_show.PodcastShow(known_folder_2, podcast_show.P2),
        ]
        shutil.copyfile(
            pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
            pathlib.Path(known_folder, "podcast_1.mp3"),
        )
        shutil.copyfile(
            pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
            pathlib.Path(known_folder, "podcast_2.mp3"),
        )
        shutil.copyfile(
            pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
            pathlib.Path(known_folder, "podcast_3.mp3"),
        )
        shutil.copyfile(
            pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
            pathlib.Path(known_folder_2, "podcast_1.mp3"),
        )
        shutil.copyfile(
            pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
            pathlib.Path(known_folder_2, "podcast_2.mp3"),
        )
        shutil.copyfile(
            pathlib.Path(test_utils.TEST_DATA_DIR, test_utils.MP3_TEST_FILE),
            pathlib.Path(known_folder_2, "podcast_3.mp3"),
        )

        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        history = pathlib.Path(self.root, "history")
        database.update_remaining_time(history, date=datetime.datetime(2020, 1, 1))
        want = f"As of 2020-01-01 00:00:00, the podcast episode backlog is 6 episodes with total duration {test_utils.TEST_FILE_LENGTH_IN_SECONDS*6}s\n"
        self.assertEqual(want, file_contents(history))

        stats = pathlib.Path(self.root, "stats")
        database.log_stats(stats)
        want = (
            f"known_folder: total duration of {test_utils.TEST_FILE_LENGTH_IN_SECONDS*3}s, 3 episodes, {test_utils.TEST_FILE_LENGTH_IN_SECONDS}s long on average\n"
            f"known_folder_2: total duration of {test_utils.TEST_FILE_LENGTH_IN_SECONDS*3}s, 3 episodes, {test_utils.TEST_FILE_LENGTH_IN_SECONDS}s long on average\n"
        )
        self.assertEqual(want, file_contents(stats))

    def test_get_specified_files(self) -> None:
        show_1_path = pathlib.Path(self.root, "show_1")
        show_1_episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        show_1 = self._create_podcast_show(
            show_1_path, podcast_show.P1, show_1_episodes, 666
        )

        show_2_path = pathlib.Path(self.root, "show_2")
        show_2_episodes = [
            "show_2_podcast_1.mp3",
            "show_2_podcast_2.mp3",
            "show_2_podcast_3.mp3",
        ]
        show_2 = self._create_podcast_show(
            show_2_path, podcast_show.P1, show_2_episodes, 666
        )

        podcast_shows = [show_1, show_2]
        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        files_to_get = {
            show_1_path: [pathlib.Path(show_1_path, show_1_episodes[1])],
            show_2_path: [pathlib.Path(show_2_path, show_2_episodes[2])],
        }

        files = database.get_specified_files(files_to_get)
        expected_files = [
            show_1.get_episode(pathlib.Path(show_1_path, show_1_episodes[1])),
            show_2.get_episode(pathlib.Path(show_2_path, show_2_episodes[2])),
        ]
        self.assertCountEqual(expected_files, files)

    def test_get_specified_files_in_ignore_list(self) -> None:
        show_1_path = pathlib.Path(self.root, "show_1")
        show_1_episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        show_1 = self._create_podcast_show(
            show_1_path, podcast_show.P1, show_1_episodes, 666
        )

        show_2_path = pathlib.Path(self.root, "show_2")
        show_2_episodes = [
            "show_2_podcast_1.mp3",
            "show_2_podcast_2.mp3",
            "show_2_podcast_3.mp3",
        ]
        show_2 = self._create_podcast_show(
            show_2_path, podcast_show.P1, show_2_episodes, 666
        )

        podcast_shows = [show_1, show_2]
        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        files_to_get = {
            show_1_path: [pathlib.Path(show_1_path, show_1_episodes[1])],
            show_2_path: [pathlib.Path(show_2_path, show_2_episodes[2])],
        }

        files = database.get_specified_files(
            files_to_get,
            files_to_ignore=[pathlib.Path(show_1_path, show_1_episodes[1])],
        )
        expected_files = [
            show_2.get_episode(pathlib.Path(show_2_path, show_2_episodes[2])),
        ]
        self.assertCountEqual(expected_files, files)

    def test_get_specified_files_missing_show(self) -> None:
        show_1_path = pathlib.Path(self.root, "show_1")
        show_1_episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        show_1 = self._create_podcast_show(
            show_1_path, podcast_show.P1, show_1_episodes, 666
        )

        podcast_shows = [show_1]
        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        files_to_get = {
            pathlib.Path("Fake_show"): [pathlib.Path(show_1_path, show_1_episodes[0])]
        }

        with self.assertRaises(podcast_database.PodcastShowPathError):
            database.get_specified_files(files_to_get)

    def test_get_specified_files_missing_episodes(self) -> None:
        show_1_path = pathlib.Path(self.root, "show_1")
        show_1_episodes = ["podcast_1.mp3", "podcast_2.mp3", "podcast_3.mp3"]
        show_1 = self._create_podcast_show(
            show_1_path, podcast_show.P1, show_1_episodes, 666
        )

        podcast_shows = [show_1]
        database = podcast_database.PodcastDatabase(podcast_shows, False)
        database.update_podcasts(allow_prompt=False)

        files_to_get = {show_1_path: [pathlib.Path("fake_path")]}

        with self.assertRaises(podcast_database.PodcastEpisodePathError):
            database.get_specified_files(files_to_get)


if __name__ == "__main__":
    unittest.main()
