import datetime
import pathlib
import random
import typing

from sqlalchemy.orm import Session

import full_podcast_episode
import models
import podcast_show
import time_helper
import user_input


class DatabaseLoadingError(Exception):
    pass


class PodcastShowPathError(Exception):
    pass


class PodcastEpisodePathError(Exception):
    pass


class PodcastDatabase(object):
    def __init__(
        self,
        podcast_shows: typing.List[podcast_show.PodcastShow],
        verbose: bool,
    ):
        self.podcast_shows = podcast_shows
        self.verbose = verbose

        # Ensure there are no duplicates.
        duplicates = []
        podcast_show_set = set()
        for x in podcast_shows:
            if x.podcast_folder in podcast_show_set:
                duplicates.append(x.podcast_folder)
            else:
                podcast_show_set.add(x.podcast_folder)

        if duplicates:
            raise Exception("Found duplicate paths: %s" % (duplicates))

    def _log(self, message: str) -> None:
        if self.verbose:
            print(message)

    def load(
        self,
        path: pathlib.Path,
        legacy_text_path: typing.Optional[pathlib.Path] = None,
        user_input_function: typing.Callable[[str], str] = input,
    ) -> int:
        """Load all the shows from the SQLite database at |path|.

        If no shows were ever saved to that database and |legacy_text_path| exists, the
        shows are imported from that text database instead. The text database is never
        modified, and the imported shows aren't written to |path| until save is called.
        """
        if path.is_file():
            engine = models.get_engine(path)
            try:
                models.upgrade_db(engine)
                with Session(engine) as session:
                    saved_shows = [
                        x.folder_name
                        for x in session.query(models.ShowModel).order_by(
                            models.ShowModel.folder_name
                        )
                    ]
                    # Having no shows left isn't a reason to go back to the old data.
                    if saved_shows or models.have_shows_been_saved(session):
                        self._log(
                            "Loading %d podcasts from %s" % (len(saved_shows), path)
                        )
                        return self._load_shows(
                            session, saved_shows, user_input_function
                        )
            finally:
                engine.dispose()

        if legacy_text_path is not None and legacy_text_path.is_file():
            print("Importing podcasts from text database %s" % (legacy_text_path))
            return self._load_legacy_text(legacy_text_path, user_input_function)

        self._log("No podcasts found in %s, not loading a database" % (path))
        return 0

    def _find_show(self, folder_name: str) -> typing.Optional[podcast_show.PodcastShow]:
        for show in self.podcast_shows:
            if show.podcast_folder.name == folder_name:
                return show
        return None

    def _confirm_removal(
        self, folder_name: str, user_input_function: typing.Callable[[str], str]
    ) -> None:
        remove_keyword = "REMOVE"
        response = user_input_function(
            "No match found for %s. Please type %s if you want to remove this podcast:\n"
            % (folder_name, remove_keyword)
        )
        if response != remove_keyword:
            raise DatabaseLoadingError("Failed to load %s." % (folder_name))

    def _load_shows(
        self,
        session: Session,
        saved_shows: typing.List[str],
        user_input_function: typing.Callable[[str], str],
    ) -> int:
        loaded = 0
        for folder_name in saved_shows:
            show = self._find_show(folder_name)
            if show:
                show.load_from_db(session)
                loaded += 1
            else:
                # Removed shows aren't loaded, so the next save drops them.
                self._confirm_removal(folder_name, user_input_function)
        return loaded

    # TODO: Remove this, and the text load and save methods in PodcastShow and
    # PodcastEpisode, once the text database has been imported.
    def _load_legacy_text(
        self, path: pathlib.Path, user_input_function: typing.Callable[[str], str]
    ) -> int:
        loaded = 0
        with open(path, "r", encoding="utf-8") as f:
            num_podcasts = int(f.readline())
            self._log("Loading %d podcasts from %s" % (num_podcasts, path))
            for _ in range(num_podcasts):
                folder_name = f.readline().strip()
                show = self._find_show(folder_name)
                if show:
                    show.load(f)
                    loaded += 1
                else:
                    self._confirm_removal(folder_name, user_input_function)
                    # The removed podcast still has to be parsed to get past it in the file.
                    # PodcastShow requires an absolute path, so make one that won't exist.
                    podcast_show.PodcastShow(
                        pathlib.Path(folder_name).absolute(),
                        podcast_show.PRIORITY_SKIP,
                    ).load(f)
        return loaded

    def save(self, path: pathlib.Path) -> None:
        """Replace the contents of the SQLite database at |path| with the current shows.

        This is a single transaction, so a failure leaves the previous contents intact.
        """
        engine = models.get_engine(path)
        try:
            models.upgrade_db(engine)
            with Session(engine) as session, session.begin():
                session.query(models.EpisodeModel).delete()
                session.query(models.ShowModel).delete()
                for show in sorted(self.podcast_shows):
                    show.save_to_db(session)
                if self.podcast_shows:
                    models.mark_shows_saved(session)
        finally:
            engine.dispose()

    def update_podcasts(
        self, allow_prompt: bool = True, run_preprocess: bool = True
    ) -> None:
        # Drop all missing podcast shows.
        self.podcast_shows = [
            podcast_show
            for podcast_show in self.podcast_shows
            if podcast_show.podcast_folder.is_dir()
        ]

        for pod in self.podcast_shows:
            if pod.priority == podcast_show.PRIORITY_SKIP:
                print("Skipping %s" % (pod))
                continue
            pod.scan_for_updates(
                allow_prompt=allow_prompt, run_preprocess=run_preprocess
            )

    def _get_all_podcast_shows_sorted_by_priority(
        self,
    ) -> typing.List[podcast_show.PodcastShow]:
        priority: typing.Dict[int, typing.List[podcast_show.PodcastShow]] = {}
        for cast in self.podcast_shows:
            if cast.priority not in priority:
                priority[cast.priority] = []
            priority[cast.priority].append(cast)

        podcast_shows = []
        for p in podcast_show.PRIORITY_RANGE:
            podcast_shows.extend(sorted(priority.get(p, [])))
        return podcast_shows

    def update_remaining_time(
        self,
        path: pathlib.Path,
        date: typing.Optional[datetime.datetime] = None,
    ) -> None:
        date = datetime.datetime.now() if date is None else date
        podcast_shows = self._get_all_podcast_shows_sorted_by_priority()
        num_remaining_episodes = sum(len(x.remaining_episodes()) for x in podcast_shows)
        remaining_duration = sum(x.remaining_time() for x in podcast_shows)

        with open(path, "a", encoding="utf-8") as f:
            f.write(
                "As of %s, the podcast episode backlog is %d episodes with total duration %s\n"
                % (
                    date.strftime("%Y-%m-%d %H:%M:%S"),
                    num_remaining_episodes,
                    time_helper.seconds_to_string(remaining_duration),
                )
            )

    def log_stats(
        self,
        path: pathlib.Path,
    ) -> None:
        podcast_shows = self._get_all_podcast_shows_sorted_by_priority()

        with open(path, "w", encoding="utf-8") as f:
            for x in podcast_shows:
                remaining_episodes = x.remaining_episodes()
                if not remaining_episodes:
                    continue
                total_duration = x.remaining_time()
                average_duration = total_duration / len(remaining_episodes)
                f.write(
                    "%s: total duration of %s, %d episodes, %s long on average\n"
                    % (
                        x.podcast_folder.name,
                        time_helper.seconds_to_string(total_duration),
                        len(remaining_episodes),
                        time_helper.seconds_to_string(average_duration),
                    )
                )

    def _get_first_episode_for_each_podcast(
        self,
        files_to_ignore: typing.Optional[typing.List[pathlib.Path]] = None,
    ) -> typing.List[full_podcast_episode.FullPodcastEpisode]:
        first_episodes = [x.first_episode(files_to_ignore) for x in self.podcast_shows]
        return [x for x in first_episodes if x]

    # TODO: Can I merge this with above by defaulting to all priorities or something like that?
    def _get_first_episode_for_each_podcast_of_priority(
        self,
        priority: int,
        files_to_ignore: typing.Optional[typing.List[pathlib.Path]] = None,
    ) -> typing.List[full_podcast_episode.FullPodcastEpisode]:
        first_episodes = [
            x.first_episode(files_to_ignore)
            for x in self.podcast_shows
            if x.priority == priority
        ]
        return [x for x in first_episodes if x]

    def get_podcast_episodes_by_priority(
        self,
        duration_limit: datetime.timedelta,
        user_prompt: user_input.PromptYesOrNo_Alias = user_input.prompt_yes_or_no,
        files_to_ignore: typing.Optional[typing.List[pathlib.Path]] = None,
    ) -> typing.List[full_podcast_episode.FullPodcastEpisode]:
        random.seed(None)
        current_duration = datetime.timedelta()
        weekly_episodes: typing.List[full_podcast_episode.FullPodcastEpisode] = []
        current_priority = min(podcast_show.PRIORITY_RANGE)
        files_to_ignore = files_to_ignore or []

        while current_duration < duration_limit:
            next_podcasts = self._get_first_episode_for_each_podcast_of_priority(
                current_priority,
                files_to_ignore=[x.path for x in weekly_episodes] + files_to_ignore,
            )
            if next_podcasts:
                picked_podcast = random.choice(next_podcasts)
                weekly_episodes.append(picked_podcast)
                current_duration += picked_podcast.duration
            else:
                current_priority += 1
                if current_priority not in podcast_show.PRIORITY_RANGE:
                    # No more priorities to examine, we are done.
                    break
                else:
                    # If there are no more podcasts for this priority, ask if we are done or should move to the next priority.
                    result = user_prompt(
                        "\nFinished adding podcasts with priority %d\nCurrently %d episodes with length %s\nContinue to priority %d?"
                        % (
                            current_priority - 1,
                            len(weekly_episodes),
                            current_duration,
                            current_priority,
                        )
                    )
                    if not result:
                        break

        return weekly_episodes

    def get_oldest_files(
        self,
        num_files_to_get: int,
        files_to_ignore: typing.Optional[typing.List[pathlib.Path]] = None,
    ) -> typing.List[full_podcast_episode.FullPodcastEpisode]:
        oldest_episodes: typing.List[full_podcast_episode.FullPodcastEpisode] = []
        files_to_ignore = [] if files_to_ignore is None else files_to_ignore
        for _ in range(num_files_to_get):
            oldest_episodes_left = self._get_first_episode_for_each_podcast(
                files_to_ignore=files_to_ignore + [x.path for x in oldest_episodes]
            )
            if not oldest_episodes_left:
                print(
                    "Only found %d old episodes, when %d were requested."
                    % (len(oldest_episodes), num_files_to_get)
                )
                break

            current_oldest = oldest_episodes_left[0]
            for episode in oldest_episodes_left[1:]:
                if current_oldest.modification_time > episode.modification_time:
                    current_oldest = episode

            oldest_episodes.append(current_oldest)

        return oldest_episodes

    def get_specified_files(
        self,
        specified_files: typing.Dict[pathlib.Path, typing.List[pathlib.Path]],
        files_to_ignore: typing.Optional[typing.List[pathlib.Path]] = None,
    ) -> typing.List[full_podcast_episode.FullPodcastEpisode]:
        files_to_ignore = [] if files_to_ignore is None else files_to_ignore

        files_to_get: typing.List[full_podcast_episode.FullPodcastEpisode] = []

        show_map = dict([(x.podcast_name, x) for x in self.podcast_shows])

        for show_name, episode_paths in specified_files.items():
            show = show_map.get(show_name.name)
            if not show:
                raise PodcastShowPathError(
                    "Given show path, %s, doesn't exist" % show_name.name
                )

            for episode_path in episode_paths:
                full_potential_path = show.podcast_folder.joinpath(episode_path)
                matching_episode = show.get_episode(full_potential_path)
                if not matching_episode:
                    raise PodcastEpisodePathError(
                        "File, %s, doesn't exists for show %s"
                        % (episode_path, show_name.name)
                    )

                if matching_episode.path not in files_to_ignore:
                    files_to_get.append(matching_episode)

        return files_to_get
