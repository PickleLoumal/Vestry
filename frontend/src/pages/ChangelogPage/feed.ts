import {
  CHANGELOG_FEED_URL,
  CHANGELOG_FEED_VERSION,
  CHANGELOG_URL,
  changelogFeedSchema,
  releaseAnchor,
} from '../../lib/changelogFeed'
import { CHANGELOG_DATA } from './data'

/** Publish the complete history from the same source as the website, atomically with it. */
export function getChangelogFeed() {
  const feed = {
    version: CHANGELOG_FEED_VERSION,
    title: 'Vestry Changelog',
    home_page_url: CHANGELOG_URL,
    feed_url: CHANGELOG_FEED_URL,
    language: 'en',
    items: [...CHANGELOG_DATA].reverse().map((entry) => {
      const url = `${CHANGELOG_URL}#${releaseAnchor(entry.version)}`
      return {
        id: url,
        url,
        title: entry.title,
        date_published: new Date(`${entry.date} UTC`).toISOString(),
        summary: entry.description,
        content_text: [
          entry.description,
          ...entry.groups.map((group) =>
            [group.type, ...group.items.map((item) => `${item.title}\n${item.description}`)].join(
              '\n\n'
            )
          ),
        ].join('\n\n'),
        tags: entry.tags,
      }
    }),
  }
  changelogFeedSchema.parse(feed)
  return feed
}
